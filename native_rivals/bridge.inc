// Included after the engine definition in each shared library.
BENCH_API int bench_init(const char* dir, int building, int quantized) {
    return guarded([&]() {
        if (engine) throw std::logic_error("already open");
        engine = std::make_unique<Engine>(dir, building, quantized);
        return engine->size();
    });
}
BENCH_API int bench_add(const char* text) {
    return guarded([&]() { engine->add(text); return 0; });
}
BENCH_API int bench_commit() {
    return guarded([]() { engine->commit(); return engine->size(); });
}
BENCH_API int bench_rank(const char* text, int k, double* out, int verify) {
    return guarded([&]() { return engine->rank(text, k, out, verify); });
}
BENCH_API int bench_close() {
    return guarded([]() { engine.reset(); return 0; });
}
