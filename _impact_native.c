/* Optional fast path for a small top-k in ImpactIndex. Little-endian IPW1/IPW2. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdint.h>
#include <string.h>

#define LIMIT 64

/* Disk records are packed. memcpy permits unaligned loads without type punning. */
#define ADD_LIST(ID, WEIGHT) do {                                              \
    const char *values = ids + count * (Py_ssize_t)sizeof(ID);                 \
    for (Py_ssize_t j = 0; j < count; ++j) {                                  \
        ID doc;                                                               \
        WEIGHT weight;                                                        \
        memcpy(&doc, ids + j * sizeof(ID), sizeof doc);                        \
        if (doc >= (uint32_t)n) {                                             \
            PyErr_SetString(PyExc_ValueError, "document ID out of range");     \
            goto done;                                                        \
        }                                                                     \
        memcpy(&weight, values + j * sizeof(WEIGHT), sizeof weight);           \
        scores[doc] += weight;                                                \
    }                                                                         \
} while (0)

/* The optional dense view visits contiguous weights for very frequent terms. */
#define ADD_DENSE(WEIGHT) do {                                                 \
    const char *values = PyBytes_AS_STRING(span);                              \
    for (Py_ssize_t j = 0; j < n; ++j) {                                      \
        WEIGHT weight;                                                        \
        memcpy(&weight, values + j * sizeof(WEIGHT), sizeof weight);           \
        scores[j] += weight;                                                  \
    }                                                                         \
} while (0)

static uint64_t record_at(const Py_buffer *buf, Py_ssize_t i) {
    uint64_t value;
    memcpy(&value, (const char *)buf->buf + i*sizeof(value), sizeof(value));
    return value;
}

static int add_pairs(const Py_buffer *records, PyObject *bonuses,
                     double *scores, Py_ssize_t n) {
    if (records->len % sizeof(uint64_t)) {
        PyErr_SetString(PyExc_ValueError, "incomplete pair record");
        return -1;
    }
    Py_ssize_t count = records->len / sizeof(uint64_t);
    for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(bonuses); ++i) {
        PyObject *pair = PyTuple_GET_ITEM(bonuses, i);
        if (!PyTuple_CheckExact(pair) || PyTuple_GET_SIZE(pair) != 2 ||
            !PyLong_CheckExact(PyTuple_GET_ITEM(pair, 0)) ||
            !PyFloat_CheckExact(PyTuple_GET_ITEM(pair, 1))) {
            PyErr_SetString(PyExc_TypeError, "expected (pair key, weight)");
            return -1;
        }
        uint64_t key = PyLong_AsUnsignedLongLong(PyTuple_GET_ITEM(pair, 0));
        if (PyErr_Occurred())
            return -1;
        double bonus = PyFloat_AS_DOUBLE(PyTuple_GET_ITEM(pair, 1));
        Py_ssize_t lo = 0, hi = count;
        while (lo < hi) {
            Py_ssize_t mid = lo + (hi-lo)/2;
            if (record_at(records, mid) < key)
                lo = mid+1;
            else
                hi = mid;
        }
        while (lo < count) {
            uint64_t value = record_at(records, lo++);
            if (value < key || value-key >= (uint64_t)n)
                break;
            scores[value-key] += bonus;
        }
    }
    return 0;
}

static PyObject *rank(PyObject *self, PyObject *args) {
    (void)self;
    Py_buffer data, records = {0};
    PyObject *postings, *result = NULL, *bonuses = NULL;
    Py_ssize_t n, k;
    int bits;
    double *scores = NULL;
    if (!PyArg_ParseTuple(args, "y*O!nin|y*O!:rank", &data, &PyTuple_Type,
                          &postings, &n, &bits, &k, &records, &PyTuple_Type, &bonuses))
        return NULL;
    if (records.obj && !bonuses) {
        PyErr_SetString(PyExc_TypeError, "pair bonuses required with pair records");
        goto done;
    }
    if (n <= 0 || (uint64_t)n > UINT32_MAX || n > PY_SSIZE_T_MAX/8 || k < 1 || k > LIMIT ||
        (bits != 32 && bits != 64)) {
        PyErr_SetString(PyExc_ValueError, "invalid index dimensions or k");
        goto done;
    }
    const int small = n <= 65536;
    const int width = (small ? 2 : 4) + bits/8;
    scores = PyMem_Calloc((size_t)n, sizeof(double));
    if (!scores) {
        PyErr_NoMemory();
        goto done;
    }
    for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(postings); ++i) {
        PyObject *span = PyTuple_GET_ITEM(postings, i);
        if (PyBytes_CheckExact(span)) {
            if ((size_t)PyBytes_GET_SIZE(span) != (size_t)n*(bits/8)) {
                PyErr_SetString(PyExc_ValueError, "wrong dense posting size");
                goto done;
            }
            if (bits == 64) ADD_DENSE(double);
            else ADD_DENSE(float);
            continue;
        }
        if (!PyTuple_CheckExact(span) || PyTuple_GET_SIZE(span) != 2 ||
            !PyLong_CheckExact(PyTuple_GET_ITEM(span, 0)) ||
            !PyLong_CheckExact(PyTuple_GET_ITEM(span, 1))) {
            PyErr_SetString(PyExc_TypeError, "expected (offset, count) integers");
            goto done;
        }
        Py_ssize_t pos = PyLong_AsSsize_t(PyTuple_GET_ITEM(span, 0));
        Py_ssize_t count = PyLong_AsSsize_t(PyTuple_GET_ITEM(span, 1));
        if (PyErr_Occurred())
            goto done;
        if (pos < 0 || pos > data.len || count < 0 || count > n ||
            count > (data.len - pos)/width) {
            PyErr_SetString(PyExc_ValueError, "invalid posting range");
            goto done;
        }
        const char *ids = (const char *)data.buf + pos;
        if (small) {
            if (bits == 64) ADD_LIST(uint16_t, double);
            else ADD_LIST(uint16_t, float);
        } else {
            if (bits == 64) ADD_LIST(uint32_t, double);
            else ADD_LIST(uint32_t, float);
        }
    }
    if (bonuses && add_pairs(&records, bonuses, scores, n) < 0)
        goto done;
    /* Visit IDs in ascending order. Equal scores keep the smaller ID. */
    double best[LIMIT] = {0};
    Py_ssize_t docs[LIMIT], used = 0;
    for (Py_ssize_t i = 0; i < n;) {
        /* Skip a block only if no score can enter the current top k. */
        if (n-i >= 8) {
            const double *s = scores + i;
            double floor = best[k-1];
            int any = (s[0] > floor) | (s[1] > floor) | (s[2] > floor) | (s[3] > floor)
                    | (s[4] > floor) | (s[5] > floor) | (s[6] > floor) | (s[7] > floor);
            if (!any) {
                i += 8;
                continue;
            }
        }
        Py_ssize_t doc = i++;
        const double score = scores[doc];
        if (!(score > best[k-1]))
            continue;
        Py_ssize_t p = used < k ? used++ : k-1;
        while (p > 0 && score > best[p-1]) {
            best[p] = best[p-1];
            docs[p] = docs[p-1];
            --p;
        }
        best[p] = score;
        docs[p] = doc;
    }
    result = PyList_New(used);
    if (!result)
        goto done;
    for (Py_ssize_t i = 0; i < used; ++i) {
        PyObject *row = Py_BuildValue("(nd)", docs[i], best[i]);
        if (!row) {
            Py_CLEAR(result);
            goto done;
        }
        PyList_SET_ITEM(result, i, row);
    }
done:
    PyMem_Free(scores);
    if (records.obj)
        PyBuffer_Release(&records);
    PyBuffer_Release(&data);
    return result;
}

static int put_term(PyObject *pool, Py_UCS4 first, Py_UCS4 second) {
    const Py_UCS4 term[] = {second ? 'b' : 'u', first, second};
    PyObject *key = PyUnicode_FromKindAndData(PyUnicode_4BYTE_KIND, term, second ? 3 : 2);
    if (!key)
        return -1;
    int rc = PyDict_SetItem(pool, key, Py_None);
    Py_DECREF(key);
    return rc;
}

/* Runs already have NFC, case folding, script boundaries and any stemming.
   Insert primary terms first, then the optional character terms, in query order. */
static PyObject *query_terms(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *runs;
    int expand;
    if (!PyArg_ParseTuple(args, "O!p:query_terms", &PyList_Type, &runs, &expand))
        return NULL;
    PyObject *pool = PyDict_New();
    if (!pool)
        return NULL;
    for (int extra = 0; extra <= expand; ++extra) {
        for (Py_ssize_t i = 0; i < PyList_GET_SIZE(runs); ++i) {
            PyObject *part = PyList_GET_ITEM(runs, i);
            if (!PyUnicode_CheckExact(part) || !PyUnicode_GET_LENGTH(part)) {
                PyErr_SetString(PyExc_TypeError, "expected nonempty text runs");
                goto fail;
            }
            const int kind = PyUnicode_KIND(part);
            const void *data = PyUnicode_DATA(part);
            Py_ssize_t length = PyUnicode_GET_LENGTH(part);
            Py_UCS4 left = PyUnicode_READ(kind, data, 0);
            if (left == 'w') {
                if (!extra && PyDict_SetItem(pool, part, Py_None) < 0)
                    goto fail;
            } else if (length == 1) {
                if (!extra && put_term(pool, left, 0) < 0)
                    goto fail;
            } else {
                int right_added = 0;
                for (Py_ssize_t j = 1; j < length; ++j) {
                    Py_UCS4 right = PyUnicode_READ(kind, data, j);
                    if (!extra) {
                        if (put_term(pool, left, right) < 0)
                            goto fail;
                    } else if (left < 0xac00 || left > 0xd7a3) {
                        if ((!right_added && put_term(pool, left, 0) < 0) ||
                            put_term(pool, right, 0) < 0)
                            goto fail;
                        right_added = 1;
                    } else {
                        right_added = 0;
                    }
                    left = right;
                }
            }
        }
    }
    return pool;
fail:
    Py_DECREF(pool);
    return NULL;
}

/* The client already has the path table for the same immutable snapshot. */
static PyObject *resolve_paths(PyObject *self, PyObject *args) {
    (void)self;
    Py_buffer ids;
    PyObject *names, *result = NULL;
    if (!PyArg_ParseTuple(args, "y*O!:resolve_paths", &ids, &PyTuple_Type, &names))
        return NULL;
    Py_ssize_t count = PyTuple_GET_SIZE(names);
    Py_ssize_t width = count <= 65536 ? 2 : 4;
    Py_ssize_t n = ids.len / width;
    if (ids.len % width || n > count) {
        PyErr_SetString(PyExc_ValueError, "wrong ID payload length");
        goto done;
    }
    result = PyList_New(n);
    if (!result)
        goto done;
    const char *ptr = ids.buf;
    for (Py_ssize_t i = 0; i < n; ++i) {
        uint32_t doc;
        if (width == 2) {
            uint16_t small;
            memcpy(&small, ptr+i*2, 2);
            doc = small;
        } else {
            memcpy(&doc, ptr+i*4, 4);
        }
        if (doc >= (size_t)count) {
            PyErr_SetString(PyExc_ValueError, "document ID out of range");
            Py_CLEAR(result);
            goto done;
        }
        PyObject *path = PyTuple_GET_ITEM(names, doc);
        Py_INCREF(path);
        PyList_SET_ITEM(result, i, path);
    }
done:
    PyBuffer_Release(&ids);
    return result;
}

static PyMethodDef methods[] = {
    {"query_terms", query_terms, METH_VARARGS, "Emit ordered, unique terms from words and CJK runs."},
    {"resolve_paths", resolve_paths, METH_VARARGS, "Map a packed sequence of document IDs to paths."},
    {"rank", rank, METH_VARARGS, "Sum matching postings and return a stable top-k."},
    {NULL, NULL, 0, NULL}
};
static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_impact_native", NULL, -1, methods, NULL, NULL, NULL, NULL
};

PyMODINIT_FUNC PyInit__impact_native(void) {
#if PY_BIG_ENDIAN
    PyErr_SetString(PyExc_ImportError, "native scoring needs a little-endian CPU");
    return NULL;
#endif
    return PyModule_Create(&module);
}
