// Optional parallel builder for a RAM-only exact index on normalized text.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <future>
#include <new>
#include <array>
#include <memory>
#include <stdexcept>
#include <string>
#include <system_error>
#include <unordered_map>
#include <unistd.h>
#include <vector>

using Index = std::unordered_map<std::string, std::vector<uint32_t>>;

struct Reader {
    int fd;
    explicit Reader(const char *path) : fd(open(path, O_RDONLY | O_CLOEXEC)) {
        if (fd < 0) throw std::system_error(errno, std::generic_category(), "open");
    }
    ~Reader() { close(fd); }
    Reader(const Reader &) = delete;
    Reader &operator=(const Reader &) = delete;
};

// Each worker owns one contiguous range of IDs. No Python object access here.
static Index collect(const char **paths, size_t first, size_t end) {
    Index index;
    char buf[32768];
    std::string word;
    for (size_t id = first; id < end; ++id) {
        Reader file(paths[id]);
        auto emit = [&] {
            if (word.empty()) return;
            auto &ids = index[word];
            if (ids.empty() || ids.back() != id) ids.push_back(static_cast<uint32_t>(id));
            word.clear();
        };
        for (;;) {
            const ssize_t n = read(file.fd, buf, sizeof buf);
            if (!n) break;
            if (n < 0) {
                if (errno == EINTR) continue;
                throw std::system_error(errno, std::generic_category(), "read");
            }
            ssize_t start = 0;
            for (ssize_t j = 0; j < n; ++j) {
                const char c = buf[j];
                if (c != ' ' && !(c >= '\t' && c <= '\r')) continue;
                word.append(buf + start, j - start);
                emit();
                start = j + 1;
            }
            word.append(buf + start, n - start);
        }
        emit();
    }
    return index;
}

// Query all parts and copy the labels once. Each ID can occur in at most one part.
constexpr int max_threads = 32;
constexpr const char *type_name = "_file_native.RamIndex";
struct Snapshot {
    std::vector<Index> parts;
    PyObject *labels = nullptr;
    ~Snapshot() { Py_XDECREF(labels); }
};
static void release(PyObject *obj) {
    delete static_cast<Snapshot *>(PyCapsule_GetPointer(obj, type_name));
}

static PyObject *lookup(PyObject *, PyObject *args) {
    PyObject *obj;
    const char *key;
    Py_ssize_t size;
    if (!PyArg_ParseTuple(args, "Oy#:lookup", &obj, &key, &size)) return nullptr;
    auto *snapshot = static_cast<Snapshot *>(PyCapsule_GetPointer(obj, type_name));
    if (!snapshot) return nullptr;
    try {
        const std::string term(key, size);
        std::array<const std::vector<uint32_t> *, max_threads> lists;
        size_t used = 0;
        Py_ssize_t count = 0;
        for (const auto &part : snapshot->parts) {
            auto it = part.find(term);
            if (it != part.end()) {
                lists[used++] = &it->second;
                count += it->second.size();
            }
        }
        PyObject *result = PyList_New(count);
        if (!result) return nullptr;
        Py_ssize_t cursor = 0;
        for (size_t j = 0; j < used; ++j)
            for (uint32_t id : *lists[j]) {
                PyObject *name = PyTuple_GET_ITEM(snapshot->labels, id);
                Py_INCREF(name);
                PyList_SET_ITEM(result, cursor++, name);
            }
        return result;
    } catch (const std::bad_alloc &) {
        return PyErr_NoMemory();
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

// Wait for native threads without holding the GIL. Restore it on exceptions too.
struct Unlock {
    PyThreadState *state = PyEval_SaveThread();
    ~Unlock() { PyEval_RestoreThread(state); }
};

static PyObject *build(PyObject *, PyObject *args) {
    PyObject *paths, *labels;
    int threads;
    if (!PyArg_ParseTuple(args, "O!O!i:build", &PyTuple_Type, &paths,
                          &PyTuple_Type, &labels, &threads)) return nullptr;
    const Py_ssize_t n = PyTuple_GET_SIZE(paths);
    if (threads < 1 || threads > max_threads || n != PyTuple_GET_SIZE(labels) || uint64_t(n) > UINT32_MAX) {
        PyErr_SetString(PyExc_ValueError, "expected one label per file and 1 to 32 threads");
        return nullptr;
    }
    try {
        auto snapshot = std::make_unique<Snapshot>();
        std::vector<const char *> names(n);
        for (Py_ssize_t i = 0; i < n; ++i) {
            PyObject *path = PyTuple_GET_ITEM(paths, i);
            char *name;
            if (!PyBytes_CheckExact(path) || !PyBytes_CheckExact(PyTuple_GET_ITEM(labels, i))) {
                PyErr_SetString(PyExc_TypeError, "expected byte paths and labels");
                return nullptr;
            }
            if (PyBytes_AsStringAndSize(path, &name, nullptr) < 0) return nullptr;
            names[i] = name;
        }
        if (threads > n) threads = static_cast<int>(n);
        {
            Unlock unlock;
            std::vector<std::future<Index>> jobs;
            for (int t = 0; t < threads; ++t)
                jobs.push_back(std::async(std::launch::async, collect, names.data(),
                                          uint64_t(n)*t/threads, uint64_t(n)*(t+1)/threads));
            for (auto &job : jobs) snapshot->parts.emplace_back(job.get());
        }
        if (PyErr_CheckSignals() < 0) return nullptr;
        Py_INCREF(labels);
        snapshot->labels = labels;
        PyObject *out = PyCapsule_New(snapshot.get(), type_name, release);
        if (out) snapshot.release();
        return out;
    } catch (const std::bad_alloc &) {
        PyErr_NoMemory();
    } catch (const std::system_error &e) {
        PyErr_SetString(PyExc_OSError, e.what());
    } catch (const std::exception &e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
    }
    return nullptr;
}

static PyMethodDef methods[] = {
    {"build", build, METH_VARARGS, "Build an immutable RAM index for byte paths and matching labels."},
    {"lookup", lookup, METH_VARARGS, "Return all matching labels in file order."},
    {nullptr, nullptr, 0, nullptr}
};
static PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_file_native", nullptr, -1, methods, nullptr, nullptr, nullptr, nullptr
};
PyMODINIT_FUNC PyInit__file_native(void) { return PyModule_Create(&module); }
