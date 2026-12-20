// PISA 0.8.2. Preserve input order so a returned ID is a corpus row.
#include "bridge.hpp"
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <numeric>
#include <unordered_map>
#include <vector>
#include <codec/simdbp.hpp>
#include <block_freq_index.hpp>
#include <cursor/block_max_scored_cursor.hpp>
#include <cursor/max_scored_cursor.hpp>
#include <cursor/scored_cursor.hpp>
#include <query/algorithm/block_max_wand_query.hpp>
#include <query/algorithm/maxscore_query.hpp>
#include <query/algorithm/ranked_or_query.hpp>
#include <mappable/mapper.hpp>
#include "query_freqs.inc"

namespace fs = std::filesystem;
using Index = pisa::block_freq_index<pisa::simdbp_block>;
using Wand = pisa::wand_data<pisa::wand_data_raw>;
using U32 = std::vector<uint32_t>;

static void sequence(std::ostream& file, U32 const& nums) {
    uint32_t n = nums.size();
    file.write(reinterpret_cast<const char*>(&n), sizeof n);
    file.write(reinterpret_cast<const char*>(nums.data()), n * sizeof(uint32_t));
}

struct Posting { U32 docs, freqs; };

// PISA 0.8.2 updates a terminal progress bar for every vocabulary entry.
struct QuietProgress {
    std::ios::iostate prior = std::cerr.rdstate();
    QuietProgress() { std::cerr.setstate(std::ios::failbit); }
    ~QuietProgress() { std::cerr.clear(prior); }
};

class Engine {
    fs::path dir;
    bool quantized;
    bool maxscore;
    std::unordered_map<std::string, uint32_t> ids;
    std::vector<Posting> postings;
    U32 lengths;
    mio::mmap_source data, bounds;
    Index index;
    Wand wand;
    std::unique_ptr<pisa::index_scorer<Wand>> scorer;

    void invert() {
        std::ofstream vocab, docs, freqs;
        for (auto f : {&vocab, &docs, &freqs}) f->exceptions(std::ios::badbit | std::ios::failbit);
        vocab.open(dir/"terms");
        docs.open(dir/"raw.docs", std::ios::binary);
        freqs.open(dir/"raw.freqs", std::ios::binary);
        std::vector<std::string_view> ordered(ids.size());
        for (auto const& [key, id] : ids) ordered[id] = key;
        for (auto key : ordered) vocab << key << '\n';
        sequence(docs, U32{uint32_t(lengths.size())});
        for (auto const& list : postings) {
            sequence(docs, list.docs);
            sequence(freqs, list.freqs);
        }
        vocab.close();
        docs.close();
        freqs.close();
        postings.clear();
        ids.clear();
    }

    void compress() {
        QuietProgress quiet;
        pisa::binary_freq_collection input((dir/"raw").c_str());
        Wand stats(lengths.begin(), lengths.size(), input, "bm25", pisa::FixedBlock(40),
                   quantized, {});
        pisa::mapper::freeze(stats, (dir/"bounds").c_str());
        Index::builder builder(lengths.size(), pisa::global_parameters{});
        pisa::bm25<Wand> bm25(stats);
        auto bits = pisa::configuration::get().quantization_bits;
        if (bits != 8) throw std::runtime_error("expected 8-bit PISA scores");
        pisa::LinearQuantizer quantize(stats.index_max_term_weight(), bits);
        uint32_t id = 0;
        for (auto const& list : input) {
            auto d = list.docs.begin();
            U32 values(list.freqs.begin(), list.freqs.end());
            if (quantized) {
                auto score = bm25.term_scorer(id);
                for (size_t j = 0; j < values.size(); ++j)
                    values[j] = quantize(score(*(d + j), values[j]));
            }
            builder.add_posting_list(values.size(), d, values.begin(),
                                     std::accumulate(values.begin(), values.end(), uint64_t{0}));
            ++id;
        }
        builder.build(index);
        pisa::mapper::freeze(index, (dir/"postings").c_str());
    }

public:
    Engine(const char* path, bool building, int mode)
        : dir(path), quantized(mode != 0), maxscore(mode == 2) {
        spdlog::set_level(spdlog::level::off);
        if (building) return;
        std::ifstream vocab(dir/"terms");
        std::string term;
        while (std::getline(vocab, term)) ids.emplace(term, ids.size());
        data = mio::mmap_source((dir/"postings").c_str());
        bounds = mio::mmap_source((dir/"bounds").c_str());
        pisa::mapper::map(index, data);
        pisa::mapper::map(wand, bounds);
        if (ids.size() != index.size() || index.num_docs() != wand.num_docs())
            throw std::runtime_error("incomplete PISA index");
        scorer = pisa::scorer::from_name(quantized ? "quantized" : "bm25", wand);
    }

    int size() const { return lengths.empty() ? index.num_docs() : lengths.size(); }

    void add(const char* text) {
        uint32_t id = lengths.size(), length = 0;
        terms(text, [&](std::string_view term) {
            auto [it, inserted] = ids.try_emplace(std::string(term), ids.size());
            if (inserted) postings.emplace_back();
            auto& list = postings[it->second];
            if (list.docs.empty() || list.docs.back() != id) {
                list.docs.push_back(id);
                list.freqs.push_back(0);
            }
            ++list.freqs.back();
            ++length;
        });
        lengths.push_back(length);
    }

    void commit() {
        if (ids.empty()) throw std::runtime_error("empty vocabulary");
        invert();
        compress();
        fs::remove(dir/"raw.docs");
        fs::remove(dir/"raw.freqs");
    }

    int rank(const char* text, int k, double* out, bool exhaustive) {
        pisa::Query q;
        terms(text, [&](std::string_view term) {
            auto it = ids.find(std::string(term));
            if (it != ids.end()) q.terms.push_back(it->second);
        });
        pisa::topk_queue top(k);
        if (exhaustive) {
            pisa::ranked_or_query search(top);
            search(pisa::make_scored_cursors(index, *scorer, q), index.num_docs());
        } else if (maxscore) {
            pisa::maxscore_query search(top);
            search(pisa::make_max_scored_cursors(index, wand, *scorer, q), index.num_docs());
        } else {
            pisa::block_max_wand_query search(top);
            search(pisa::make_block_max_scored_cursors(index, wand, *scorer, q), index.num_docs());
        }
        top.finalize();
        int n = 0;
        for (auto const& [score, id] : top.topk()) {
            out[2*n] = id;
            out[2*n+1] = score;
            ++n;
        }
        return n;
    }
};
#include "bridge.inc"
