// Feed pre-analyzed terms directly to the same C++ library. Verify outside the timer.
#include <algorithm>
#include <chrono>
#include <dlfcn.h>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

template<class F>
F symbol(void* library, const char* name) {
    auto* result = dlsym(library, name);
    if (!result) throw std::runtime_error(dlerror());
    return reinterpret_cast<F>(result);
}

struct Request { std::string query, ids; };

int main(int argc, char** argv) try {
    if (argc != 6) throw std::invalid_argument("expected library, index, mode, depth, size");
    void* lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) throw std::runtime_error(dlerror());
    auto init = symbol<int(*)(const char*, int, int)>(lib, "bench_init");
    auto rank = symbol<int(*)(const char*, int, double*, int)>(lib, "bench_rank");
    auto close = symbol<int(*)()>(lib, "bench_close");
    auto error = symbol<const char*(*)()>(lib, "bench_error");
    int depth = std::stoi(argv[4]);
    if (depth < 1 || depth > 100000) throw std::invalid_argument("depth");
    int count = init(argv[2], 0, std::stoi(argv[3]));
    if (count < 0) throw std::runtime_error(error());
    if (count != std::stoi(argv[5])) throw std::runtime_error("wrong document count");

    std::vector<Request> rows;
    for (std::string line; std::getline(std::cin, line);) {
        auto tab = line.find('\t');
        if (tab == line.npos) throw std::invalid_argument("missing expected IDs");
        rows.push_back({line.substr(0, tab), line.substr(tab + 1)});
    }
    if (rows.empty()) throw std::invalid_argument("no requests");
    std::vector<double> hits(2 * depth);
    for (size_t j = 0; j < std::max<size_t>(4096, rows.size()); ++j) {
        if (rank(rows[j % rows.size()].query.c_str(), depth, hits.data(), 0) < 0)
            throw std::runtime_error(error());
    }
    using namespace std::chrono;
    std::vector<long long> times;
    times.reserve(rows.size());
    for (const auto& row : rows) {
        auto start = steady_clock::now();
        int n = rank(row.query.c_str(), depth, hits.data(), 0);
        auto elapsed = steady_clock::now() - start;
        if (n < 0) throw std::runtime_error(error());
        std::string ids;
        for (int j = 0; j < n; ++j) {
            if (j) ids += ',';
            ids += std::to_string(static_cast<int>(hits[2*j]));
        }
        if (ids != row.ids) throw std::runtime_error("C++ ID mismatch");
        times.push_back(duration_cast<nanoseconds>(elapsed).count());
    }
    if (close() < 0) throw std::runtime_error(error());
    for (auto t : times) std::cout << t << '\n';
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
