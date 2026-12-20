// Benchmark-only reader for files produced by mapped.make. The mapper owns the bytes.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <new>
#include <stdexcept>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <vector>

namespace {
using Id = uint32_t;
using Short = uint16_t;

static void check(bool valid) {
    if (!valid)
        throw std::invalid_argument("invalid mapped benchmark index");
}

// An odd key length can leave the next field unaligned.
template <class T> T get(const char *p) {
    T value;
    std::memcpy(&value, p, sizeof(value));
    return value;
}

struct Term {
    // The low 16 bits count single occurrences. The high bits count the
    // documents with stored scores. Dense lists store n scores instead.
    Id position, counts, start, count;
    Short word, family;
    double idf;
    const char *rows;
};

struct Search {
    const char *bytes;
    size_t size;
    Id slots, pairs, n;
    bool compressed;
    std::vector<double> scores;
    std::unordered_set<Id> seen, done;
    struct Bonus {
        Term left;
        Short right;
        double value;
    };
    std::vector<Bonus> bonus;
    Term previous{};

    Search(const char *p, size_t len) : bytes(p), size(len) {
        check(size >= 16);
        compressed = !std::memcmp(p, "IPM4", 4);
        check(compressed || !std::memcmp(p, "IPM3", 4));
        slots = get<Id>(p + 4);
        pairs = get<Id>(p + 8);
        n = get<Id>(p + 12);
        check(n && n <= 65535 && slots && !(slots & (slots - 1)) &&
              16ULL + 4ULL * slots + 24ULL * n <= pairs && pairs <= size);
        scores.resize(n);
    }

    Term find(std::string_view key) const {
        Id h = 2166136261U;
        for (unsigned char c : key)
            h = (h ^ c) * 16777619U;
        Id pos = (h ^ (h >> 16)) & (slots - 1);
        for (Id probes = 0; probes < slots; ++probes, pos = (pos + 1) & (slots - 1)) {
            const Id offset = get<Id>(bytes + 16 + 4ULL * pos);
            if (!offset)
                return {};
            check(offset >= 16ULL + 4ULL * slots + 24ULL * n && offset + 24ULL <= pairs);
            const auto p = bytes + offset;
            size_t len = get<Short>(p) & 0x3fff;
            check(offset + 24ULL + len <= pairs);
            if (len != key.size() || std::memcmp(key.data(), p + 24, len))
                continue;
            Term t{offset,
                   get<Id>(p + 4),
                   get<Id>(p + 8),
                   get<Id>(p + 12),
                   get<Short>(p + 2),
                   Short(get<Short>(p) >> 14),
                   get<double>(p + 16),
                   p + 24 + len};
            const auto need = !compressed || t.count < 32 ? 4ULL * t.count : 8 * ((t.count + 63ULL) / 64);
            check(t.counts && Short(t.counts) + (t.counts >> 16) <= n && std::isfinite(t.idf) &&
                  t.idf > 0 && pairs + uint64_t(t.start) + need <= size &&
                  offset + 24ULL + len + (t.family == 3 ? 4 * n : Short(t.counts)) <= pairs);
            return t;
        }
        throw std::invalid_argument("no empty hash slot");
    }

    // Score each distinct term once. Apply word-pair bonuses only after
    // scoring every term to preserve IndexPier's floating-point order.
    void add(Term t) {
        if (t.position && seen.insert(t.position).second) {
            if (t.family == 3) {
                for (Id j = 0; j < n; ++j)
                    scores[j] += get<float>(t.rows + 4 * j);
            } else {
                const auto scale = bytes + 16 + 4ULL * slots + 8ULL * n * t.family;
                const auto weight = t.family ? t.idf : std::pow(t.idf, 1.25);
                const char *p = t.rows;
                const char *end = bytes + pairs;
                Id next = 0;
                for (unsigned i = 0; i < Short(t.counts); ++i) {
                    check(p < end);
                    const auto gap = static_cast<unsigned char>(*p++);
                    Id doc = next + gap;
                    if (gap == 255) {
                        check(end - p >= 2);
                        doc = get<Short>(p);
                        p += 2;
                    }
                    check(doc >= next && doc < n);
                    next = doc + 1;
                    scores[doc] += float(weight * get<double>(scale + 8 * doc));
                }
                // Remaining IDs and their precomputed FP32 scores are separate columns.
                const auto other = t.counts >> 16;
                check(end - p >= 6 * other);
                const auto weights = p + 2 * other;
                for (Id i = 0; i < other; ++i) {
                    const auto doc = get<Short>(p + 2 * i);
                    check(doc < n);
                    scores[doc] += get<float>(weights + 4 * i);
                }
            }
        }
        if (previous.word && previous.count && t.word &&
            done.insert((Id(previous.word) << 16) | t.word).second)
            bonus.push_back({previous, t.word, .375 * (previous.idf + t.idf)});
        previous = t;
    }

    // This is the exact binary key from the IndexPier v1 snapshot.
    void character(Py_UCS4 a, Py_UCS4 b) {
        uint64_t key = ((uint64_t(a) << 32) | b) << 8;
        add(find({reinterpret_cast<const char *>(&key), sizeof key}));
    }

    void packed_bonus(const char *p, Id count, Short word, double value) {
        // The directory contains the first key and a byte offset for each block.
        const Id target = Id(word) * n;
        const Id blocks = Id((count + 63ULL) / 64);
        Id lo = 0, hi = blocks;
        while (lo < hi) {
            const auto mid = lo + (hi - lo) / 2;
            if (get<Id>(p + 8ULL * mid) <= target)
                lo = mid + 1;
            else
                hi = mid;
        }
        const auto remaining = size - size_t(p - bytes);
        for (Id block = lo ? lo - 1 : 0; block < blocks; ++block) {
            const auto base = get<Id>(p + 8ULL * block);
            if (base >= target + n)
                break;
            const auto offset = get<Id>(p + 8ULL * block + 4);
            check(offset >= 8ULL * blocks && offset < remaining);
            const Id width = static_cast<unsigned char>(p[offset]);
            check(width <= 31);
            const Id len = std::min<Id>(64, count - block * 64);
            const Id low_bytes = (width * len + 7) / 8;
            check(offset + 1ULL + low_bytes < remaining);
            const char *low = p + offset + 1;
            const char *high = low + low_bytes;
            const Id mask = (Id{1} << width) - 1;
            Id i = 0;
            for (Id at = 0; i < len; ++at) {
                check(at < 24 && offset + 1ULL + low_bytes + at < remaining);
                unsigned bits = static_cast<unsigned char>(high[at]);
                while (bits) {
                    check(i < len);
                    const auto upper = 8 * at + __builtin_ctz(bits) - i;
                    bits &= bits - 1;
                    const auto b = width * i;
                    const auto *src = low + b / 8;
                    uint64_t x = 0;
                    const auto available = size_t(bytes + size - src);
                    if (available >= 8)
                        x = get<uint64_t>(src);
                    else
                        std::memcpy(&x, src, available);
                    uint64_t key = base + uint64_t(i) + (uint64_t(upper) << width) +
                                   ((x >> (b & 7)) & mask);
                    if (key >= target + n)
                        return;
                    if (key >= target)
                        scores[key - target] += value;
                    ++i;
                }
            }
        }
    }

    void run(PyObject *tokens) {
        // Match the two-pass feature order in IndexPier. Word boundaries also
        // break the chain of adjacent terms when a lookup has no matches.
        bool expand = false;
        for (int pass = 0; pass < 2 && (!pass || expand); ++pass) {
            for (Py_ssize_t j = 0; j < PyList_GET_SIZE(tokens); ++j) {
                auto s = PyList_GET_ITEM(tokens, j);
                check(PyUnicode_CheckExact(s) && PyUnicode_GET_LENGTH(s));
                auto a = PyUnicode_READ_CHAR(s, 0);
                auto len = PyUnicode_GET_LENGTH(s);
                if (a == 'w') {
                    if (!pass) {
                        Py_ssize_t length;
                        auto name = PyUnicode_AsUTF8AndSize(s, &length);
                        check(name != nullptr);
                        add(find({name, size_t(length)}));
                    }
                } else {
                    if (!pass && len == 1)
                        character(a, 0);
                    for (Py_ssize_t i = 1; i < len; ++i) {
                        auto b = PyUnicode_READ_CHAR(s, i);
                        const bool extra = a < 0xac00 || a > 0xd7a3;
                        if (!pass) {
                            character(a, b);
                            expand |= extra;
                        } else if (extra) {
                            character(a, 0);
                            character(b, 0);
                        }
                        a = b;
                    }
                }
            }
        }
        for (const auto &link : bonus) {
            const char *p = bytes + pairs + link.left.start;
            if (compressed && link.left.count >= 32) {
                packed_bonus(p, link.left.count, link.right, link.value);
                continue;
            }
            const auto target = Id(link.right) << 16;
            Id low = 0, high = link.left.count;
            while (low < high) {
                const auto mid = low + (high - low) / 2;
                if (get<Id>(p + 4ULL * mid) < target)
                    low = mid + 1;
                else
                    high = mid;
            }
            for (; low < link.left.count; ++low) {
                Id entry = get<Id>(p + 4ULL * low);
                if ((entry >> 16) != link.right)
                    break;
                const auto doc = Short(entry);
                check(doc < n);
                scores[doc] += link.value;
            }
        }
    }

    PyObject *result(unsigned k) const {
        struct Hit {
            Id doc;
            double score;
        };
        Hit top[64]{};
        for (Id doc = 0; doc < n; ++doc) {
            if (n - doc >= 8) {
                const auto *p = scores.data() + doc;
                const double floor = top[k - 1].score;
                if (!((p[0] > floor) | (p[1] > floor) | (p[2] > floor) | (p[3] > floor) |
                      (p[4] > floor) | (p[5] > floor) | (p[6] > floor) | (p[7] > floor))) {
                    doc += 7;
                    continue;
                }
            }
            const double value = scores[doc];
            if (value <= top[k - 1].score)
                continue;
            check(std::isfinite(value));
            unsigned p = k - 1;
            while (p && value > top[p - 1].score) {
                top[p] = top[p - 1];
                --p;
            }
            top[p] = {doc, value};
        }
        while (k && !top[k - 1].score)
            --k;
        auto list = PyList_New(k);
        if (!list)
            return nullptr;
        for (unsigned i = 0; i < k; ++i) {
            auto item = Py_BuildValue("(Id)", top[i].doc, top[i].score);
            if (!item) {
                Py_DECREF(list);
                return nullptr;
            }
            PyList_SET_ITEM(list, i, item);
        }
        return list;
    }
};

PyObject *rank(PyObject *, PyObject *args) {
    Py_buffer raw;
    PyObject *runs;
    int k;
    if (!PyArg_ParseTuple(args, "y*O!i:rank", &raw, &PyList_Type, &runs, &k))
        return nullptr;
    PyObject *output = nullptr;
    try {
        if (k <= 0 || k > 64)
            throw std::invalid_argument("expected 1..64 hits");
        Search search(static_cast<const char *>(raw.buf), size_t(raw.len));
        search.run(runs);
        output = search.result(k);
    } catch (const std::bad_alloc &) {
        PyErr_NoMemory();
    } catch (const std::exception &e) {
        if (!PyErr_Occurred())
            PyErr_SetString(PyExc_ValueError, e.what());
    }
    PyBuffer_Release(&raw);
    return output;
}

PyMethodDef methods[] = {{"rank", rank, METH_VARARGS, "Search a local test fixture."}, {}};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_mapped", nullptr, -1, methods,
                      nullptr, nullptr, nullptr, nullptr};
} // namespace
PyMODINIT_FUNC PyInit__mapped() {
    return PyModule_Create(&module);
}
