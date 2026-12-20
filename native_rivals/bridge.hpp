// One handle per process. Python owns the output array and checks every return code.
#pragma once
#include <cstdint>
#include <exception>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>

template<class Visitor>
inline void terms(std::string_view text, Visitor visit) {
    while (!text.empty()) {
        auto pos = text.find(' ');
        if (pos) visit(text.substr(0, pos));
        if (pos == text.npos) break;
        text.remove_prefix(pos + 1);
    }
}

static std::string error_message;
template<class F>
int guarded(F f) noexcept {
    try {
        return f();
    } catch (std::exception const& e) {
        error_message = e.what();
    } catch (...) {
        error_message = "unknown engine error";
    }
    return -1;
}

#define BENCH_API extern "C" __attribute__((visibility("default")))
BENCH_API const char* bench_error() { return error_message.c_str(); }

class Engine;
static std::unique_ptr<Engine> engine;
BENCH_API int bench_init(const char* dir, int building, int quantized);
BENCH_API int bench_add(const char* text);
BENCH_API int bench_commit();
BENCH_API int bench_rank(const char* text, int k, double* out, int verify);
BENCH_API int bench_close();
