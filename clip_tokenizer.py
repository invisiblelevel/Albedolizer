"""
clip_tokenizer.py — маленький CLIP BPE-токенайзер без зависимости от transformers.

Повторяет tokenization CLIP ViT-B/32 (byte-level BPE + lowercase),
проверен на совпадение id с HuggingFace CLIPTokenizer для всех промптов
классификатора. transformers тянет за собой huggingface-hub и десятки МБ,
а нужен здесь только этот файл.
"""
import json
import os
import re

SOT = "<|startoftext|>"
EOT = "<|endoftext|>"
CONTEXT_LENGTH = 77


def _bytes_to_unicode():
    bs = (list(range(ord("!"), ord("~") + 1))
          + list(range(ord("¡"), ord("¬") + 1))
          + list(range(ord("®"), ord("ÿ") + 1)))
    cs = bs[:]
    n = 0
    for b in range(2 ** 8):
        if b not in bs:
            bs.append(b)
            cs.append(2 ** 8 + n)
            n += 1
    return dict(zip(bs, [chr(c) for c in cs]))


def _get_pairs(word):
    pairs = set()
    prev = word[0]
    for ch in word[1:]:
        pairs.add((prev, ch))
        prev = ch
    return pairs


def _whitespace_clean(text):
    text = re.sub(r"\s+", " ", text)
    return text.strip()


class CLIPTokenizer:
    """Минимальный CLIP-токенайзер (совместим с CLIPTokenizer из transformers)."""

    def __init__(self, model_dir):
        vocab_path = os.path.join(model_dir, "vocab.json")
        merges_path = os.path.join(model_dir, "merges.txt")
        with open(vocab_path, "r", encoding="utf-8") as f:
            self.encoder = json.load(f)

        merges = []
        with open(merges_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                merges.append(tuple(line.split()))
        self.bpe_ranks = dict(zip(merges, range(len(merges))))

        self.byte_encoder = _bytes_to_unicode()
        self.cache = {}
        self.sot_id = self.encoder.get(SOT, 49406)
        self.eot_id = self.encoder.get(EOT, 49407)
        self.pad_id = self.eot_id
        self.context_length = CONTEXT_LENGTH

    # ─── разбиение на «слова» (аналог regex \$p{L}/\$p{N}) ───
    def _split(self, text):
        out = []
        i, n = 0, len(text)
        specials = (SOT, EOT)
        while i < n:
            matched = False
            for sp in specials:
                if text.startswith(sp, i):
                    out.append(sp)
                    i += len(sp)
                    matched = True
                    break
            if matched:
                continue
            if text[i].isspace():
                i += 1
                continue
            # контракции: 's 't 're 've 'm 'll 'd
            if text[i] == "'" and i + 1 < n:
                for suf in ("re", "ve", "ll", "s", "t", "m", "d"):
                    if text.startswith(suf, i + 1):
                        out.append("'" + suf)
                        i += 1 + len(suf)
                        matched = True
                        break
                if matched:
                    continue
            ch = text[i]
            if ch.isalpha():
                j = i
                while j < n and text[j].isalpha():
                    j += 1
                out.append(text[i:j])
                i = j
            elif ch.isdigit():
                out.append(ch)
                i += 1
            else:
                j = i
                while j < n:
                    c = text[j]
                    if c.isspace() or c.isalpha() or c.isdigit():
                        break
                    # не «съедаем» начало контракции/спецтокена
                    if c == "'" and j > i:
                        break
                    if text.startswith(SOT, j) or text.startswith(EOT, j):
                        break
                    j += 1
                if j == i:
                    j = i + 1
                out.append(text[i:j])
                i = j
        return out

    def _bpe(self, token):
        if token in self.cache:
            return self.cache[token]
        word = tuple(token[:-1]) + (token[-1] + "</w>",)
        pairs = _get_pairs(word)
        if not pairs:
            return token + "</w>"

        while True:
            bigram = min(pairs, key=lambda p: self.bpe_ranks.get(p, float("inf")))
            if bigram not in self.bpe_ranks:
                break
            first, second = bigram
            new_word = []
            i = 0
            while i < len(word):
                try:
                    j = word.index(first, i)
                except ValueError:
                    new_word.extend(word[i:])
                    break
                new_word.extend(word[i:j])
                i = j
                if word[i] == first and i < len(word) - 1 and word[i + 1] == second:
                    new_word.append(first + second)
                    i += 2
                else:
                    new_word.append(word[i])
                    i += 1
            word = tuple(new_word)
            if len(word) == 1:
                break
            pairs = _get_pairs(word)

        word = " ".join(word)
        self.cache[token] = word
        return word

    def encode(self, text):
        """Текст → список id (SOT ... EOT), без паддинга."""
        text = _whitespace_clean(text).lower()
        bpe_tokens = []
        for token in self._split(text):
            if token in (SOT, EOT):
                bpe_tokens.append(self.sot_id if token == SOT else self.eot_id)
                continue
            token = "".join(self.byte_encoder[b] for b in token.encode("utf-8"))
            bpe_tokens.extend(self.encoder[t] for t in self._bpe(token).split(" "))
        ids = [self.sot_id] + bpe_tokens[:self.context_length - 2] + [self.eot_id]
        return ids

    def encode_batch(self, texts):
        """Список текстов → (input_ids [N,77], attention_mask [N,77])."""
        rows = []
        for t in texts:
            ids = self.encode(t)
            mask = [1] * len(ids)
            pad = self.context_length - len(ids)
            if pad > 0:
                ids = ids + [self.pad_id] * pad
                mask = mask + [0] * pad
            rows.append((ids[:self.context_length], mask[:self.context_length]))
        return ([r[0] for r in rows], [r[1] for r in rows])
