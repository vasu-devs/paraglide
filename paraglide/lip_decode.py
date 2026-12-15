"""Video-only decoding. Imported by the isolated numerical worker, never GTK.

The transformer heads read ordered, hash-checked streams of little-endian
float32 arrays. There are no serialized objects to reconstruct.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

DIM = 768
HEAD_DIM = 64  # 12 visual heads or 8 language heads
PIECES = 5049
EOS = PIECES-1


def untokenize(ids, tokens):
    return "".join(tokens[i] for i in ids if 1 < i < EOS).replace("▁", " ").strip().lower()


def greedy(logp):
    """Collapse identical neighbours before removing the CTC blank."""
    path = logp.argmax(axis=1)
    changed = np.r_[True, path[1:] != path[:-1]]
    return tuple(int(i) for i in path[changed] if 1 < i < EOS)


def normalize(x, affine):
    scale, bias = affine
    y = x-x.mean(-1, keepdims=True)
    return y*(scale/np.sqrt((y*y).mean(-1, keepdims=True)+1e-12))+bias


def linear(x, affine):
    weight, bias = affine
    return x@weight.T+bias


def split(x):
    return x.reshape(len(x), -1, HEAD_DIM)


def attend(q, k, v, out):
    # Each beam has its own self-attention history. The projected video
    # is shared by every beam, without copying it for individual queries.
    score = np.einsum("bhd,bthd->bht", q, k)*(1/math.sqrt(HEAD_DIM))
    alpha = np.exp(score-score.max(axis=-1, keepdims=True))
    alpha /= alpha.sum(axis=-1, keepdims=True)
    value = np.einsum("bht,bthd->bhd", alpha, v)
    return linear(value.reshape(len(q), -1), out)


def self_attention(y, projections, history):
    query, key, value, out = projections
    k = split(linear(y, key))[:, None]
    v = split(linear(y, value))[:, None]
    if history is not None:
        k = np.concatenate((history[0], k), 1)
        v = np.concatenate((history[1], v), 1)
    return attend(split(linear(y, query)), k, v, out), (k, v)


def log_probs(z):
    z -= z.max(axis=1, keepdims=True)
    return z-np.log(np.exp(z).sum(axis=1, keepdims=True))


class Tensors:
    def __init__(self, path, dim):
        self.raw = np.memmap(path, mode="r", dtype="<f4")
        self.dim, self.start = dim, 0

    def read(self, *shape):
        lo, self.start = self.start, self.start+math.prod(shape)
        return np.asarray(self.raw[lo:self.start]).reshape(shape)

    def norm(self):
        return self.read(self.dim), self.read(self.dim)

    def affine(self, inputs=None, outputs=None):
        return self.read(outputs or self.dim, inputs or self.dim), self.read(outputs or self.dim)

    def projections(self):
        return tuple(self.affine() for _ in range(4))

    def complete(self):
        if self.start != len(self.raw):
            raise ValueError("Incorrect decoder tensor sizes")


class Language:
    """Next-piece probabilities conditioned only on the current candidate."""
    def __init__(self, path):
        data = Tensors(path, 512)
        self.embedding = data.read(PIECES, 128)
        self.input = data.affine(128), data.norm()
        self.layers = [(data.projections(), data.affine(outputs=2048), data.affine(2048),
                        data.norm(), data.norm()) for _ in range(16)]
        self.output = data.norm(), data.affine(outputs=PIECES)
        data.complete()

    def step(self, ids, history):
        x = np.maximum(0., normalize(linear(self.embedding[ids], self.input[0]), self.input[1]))
        states = []
        for i, (projections, up, down, ff_norm, attn_norm) in enumerate(self.layers):
            y = normalize(x, attn_norm)
            value, state = self_attention(y, projections, history[i] if history else None)
            x = x+value
            x = x+linear(np.maximum(linear(normalize(x, ff_norm), up), 0.), down)
            states.append(state)
        return log_probs(linear(normalize(x, self.output[0]), self.output[1])), states


@dataclass
class Layer:
    self_attn: tuple
    cross_attn: tuple
    expand: tuple
    project: tuple
    norms: tuple

    def prepare(self, video):
        _, key, value, _ = self.cross_attn
        return split(linear(video, key))[None, :], split(linear(video, value))[None, :]

    def step(self, x, history, memory):
        y = normalize(x, self.norms[0])
        attended, state = self_attention(y, self.self_attn, history)
        x = x+attended
        query, _, _, out = self.cross_attn
        q = split(linear(normalize(x, self.norms[1]), query))
        x = x+attend(q, *memory, out)
        wide = linear(normalize(x, self.norms[2]), self.expand)
        x = x+linear(np.maximum(wide, 0.), self.project)
        return x, state


class Decoder:
    def __init__(self, path, language=None):
        self.language = language
        data = Tensors(path, DIM)
        self.embedding = data.read(PIECES, DIM)
        self.layers = [
            Layer(data.projections(), data.projections(),
                  data.affine(outputs=DIM*4), data.affine(DIM*4),
                  tuple(data.norm() for _ in range(3)))
            for _ in range(6)]
        self.norm = data.norm()
        self.output = data.affine(outputs=PIECES)
        data.complete()
        self.freq = np.exp(np.arange(0, DIM, 2, dtype=np.float32)*(-math.log(10000)/DIM))

    def step(self, ids, position, histories, memory):
        phase = position*self.freq
        x = self.embedding[ids]*math.sqrt(DIM)
        x[:, 0::2] += np.sin(phase)
        x[:, 1::2] += np.cos(phase)
        states = []
        for layer, history, frames in zip(self.layers, histories, memory):
            x, state = layer.step(x, history, frames)
            states.append(state)
        return log_probs(linear(normalize(x, self.norm), self.output)), states

    def decode(self, video, logp, width=10, weight=.2, strength=.25, bonus=.5):
        """Beam search over visual attention, frame evidence and word context.

        Keep cumulative prefix mass in float64. EOS uses the probability
        of the exact CTC sequence, not the mass of all longer phrases.
        """
        memory = [layer.prepare(video) for layer in self.layers]
        states = [None]*len(self.layers)
        history = None
        prefixes = [()]
        last = np.array([EOS])
        cumulative = np.array([0.])
        ctc = Prefixes(logp)
        finished = []
        for step in range(min(120, len(logp))):
            scores, states = self.step(last, step, states, memory)
            scores *= 1-weight
            if self.language is not None:
                context, history = self.language.step(last, history)
                # Offset the language model's bias towards very short phrases.
                scores += strength*context+bonus
            endings = cumulative+scores[:, EOS]+weight*ctc.exact()
            finished.extend(zip(endings.tolist(), prefixes))
            finished.sort(reverse=True)
            del finished[width:]
            scores[:, [0, 1, EOS]] = -np.inf
            k = width*4
            top = np.argpartition(-scores, k, axis=1)[:, :k]
            extension = cumulative[:, None]+np.take_along_axis(scores, top, axis=1)
            joint = extension+weight*ctc.scores(last, top)
            # Heuristic beam pruning. There is also a hard limit on steps.
            if len(finished) >= width and joint.max() <= finished[-1][0]:
                break
            if finished and joint.max() < finished[0][0]-12:
                break
            ranks = np.argsort(-joint, axis=None)[:width]
            src, col = np.unravel_index(ranks, joint.shape)
            last = top[src, col]
            cumulative = extension[src, col]
            prefixes = [prefixes[b]+(int(token),) for b, token in zip(src, last)]
            states = [(k[src], v[src]) for k, v in states]
            if history:
                history = [(k[src], v[src]) for k, v in history]
            ctc.extend(src, col)
        return finished


class Prefixes:
    """Batched CTC prefix probabilities for a short, bounded utterance."""
    def __init__(self, logp):
        self.prob = np.exp(logp.astype(np.float64))
        self.blank = self.prob[:, 0]
        self.silent = np.cumprod(self.blank)[None, :]
        self.sound = np.zeros_like(self.silent)
        self.start = 1.

    def exact(self):
        return np.log(np.maximum(1e-300, self.silent[:, -1]+self.sound[:, -1]))

    def scores(self, previous, candidates):
        # For equal successive tokens CTC requires an intervening blank.
        self.token = self.prob.T[candidates]
        self.first = np.empty_like(self.token)
        self.first[:, :, 0] = self.start
        changed = candidates != previous[:, None]
        self.first[:, :, 1:] = self.silent[:, None, :-1]+self.sound[:, None, :-1]*changed[:, :, None]
        self.first *= self.token
        return np.log(np.maximum(1e-300, self.first.sum(axis=-1)))

    def extend(self, src, col):
        token = self.token[src, col]
        end = self.first[src, col].copy()
        quiet = np.zeros_like(end)
        for i in range(1, len(self.blank)):
            quiet[:, i] = (quiet[:, i-1]+end[:, i-1])*self.blank[i]
            end[:, i] += end[:, i-1]*token[:, i]
        self.sound, self.silent = end, quiet
        self.start = 0.
