// Standalone IResearch. One input batch, no deletes or sorting, one segment.
#include "bridge.hpp"
#include <algorithm>
#include <array>
#include <vector>
#include "analysis/token_attributes.hpp"
#include "analysis/token_stream.hpp"
#include "index/directory_reader.hpp"
#include "index/index_writer.hpp"
#include "index/norm.hpp"
#include "search/bm25.hpp"
#include "search/boolean_filter.hpp"
#include "search/score.hpp"
#include "search/term_filter.hpp"
#include "store/mmap_directory.hpp"
#include "utils/attribute_helper.hpp"
#include "utils/index_utils.hpp"

namespace {
struct Body : irs::token_stream {
    std::string_view text;
    std::tuple<irs::term_attribute, irs::increment> attrs;
    irs::attribute* get_mutable(irs::type_info::type_id type) noexcept final {
        return irs::get_mutable(attrs, type);
    }
    bool next() final {
        if (text.empty()) return false;
        auto pos = text.find(' ');
        std::get<0>(attrs).value = irs::ViewCast<irs::byte_type>(text.substr(0, pos));
        text.remove_prefix(pos == text.npos ? text.size() : pos + 1);
        return true;
    }
    std::string_view name() const noexcept { return "body"; }
    irs::IndexFeatures index_features() const noexcept { return irs::IndexFeatures::FREQ; }
    irs::features_t features() const noexcept {
        static constexpr std::array ids{irs::type<irs::Norm2>::id()};
        return ids;
    }
    irs::token_stream& get_tokens() { return *this; }
};

auto feature(irs::type_info::type_id id) {
    irs::ColumnInfo info{irs::type<irs::compression::none>::get(), {}, false};
    irs::FeatureWriterFactory factory{};
    if (id == irs::type<irs::Norm2>::id()) factory = &irs::Norm2::MakeWriter;
    return std::make_pair(info, factory);
}
}

class Engine {
    irs::MMapDirectory dir;
    irs::BM25 bm25;
    irs::Scorer* scorer = &bm25;
    irs::Scorers order;
    irs::IndexWriter::ptr writer;
    std::unique_ptr<irs::IndexWriter::Transaction> batch;
    irs::DirectoryReader reader;
    int count = 0;
public:
    Engine(const char* path, bool building, bool) : dir(path) {
        irs::formats::init();
        auto codec = irs::formats::get("1_5simd");
        if (!codec) throw std::runtime_error("IResearch codec unavailable");
        if (building) {
            irs::IndexWriterOptions opts;
            opts.features = feature;
            opts.reader_options.scorers = {&scorer, 1};
            opts.segment_pool_size = 1;
            writer = irs::IndexWriter::Make(dir, codec, irs::OM_CREATE, opts);
            batch = std::make_unique<irs::IndexWriter::Transaction>(*writer);
        } else {
            irs::IndexReaderOptions opts;
            opts.scorers = {&scorer, 1};
            reader = irs::DirectoryReader(dir, codec, opts);
            if (reader->size() != 1 || reader->docs_count() != reader->live_docs_count())
                throw std::runtime_error("expected one unchanged IResearch segment");
            count = reader->docs_count();
            order = irs::Scorers::Prepare(scorer);
        }
    }
    int size() const { return count; }
    void add(const char* text) {
        Body body;
        body.text = text;
        auto doc = batch->Insert(true);
        if (!doc.Insert<irs::Action::INDEX>(body))
            throw std::runtime_error("IResearch insertion failed");
        ++count;
    }
    void commit() {
        if (!batch->Commit()) throw std::runtime_error("IResearch batch failed");
        batch.reset();
        if (!writer->Commit()) throw std::runtime_error("IResearch commit failed");
        writer.reset();
    }
    int rank(const char* text, int k, double* out, bool exhaustive) {
        if (!*text) return 0;
        irs::Or query;
        terms(text, [&](std::string_view term) {
            auto& part = query.add<irs::by_term>();
            *part.mutable_field() = "body";
            part.mutable_options()->term = irs::ViewCast<irs::byte_type>(term);
        });
        auto filter = query.prepare({.index = reader, .scorers = order});
        irs::WandContext wand{};
        if (!exhaustive) wand = {.index = 0, .strict = true};
        using Hit = std::pair<float, uint32_t>;
        auto best = [](Hit a, Hit b) {
            return a.first != b.first ? a.first > b.first : a.second < b.second;
        };
        std::vector<Hit> heap;
        heap.reserve(k);
        for (auto& segment : reader) {
            auto docs = filter->execute(irs::ExecutionContext{
                .segment = segment, .scorers = order, .wand = wand});
            auto* score = irs::get_mutable<irs::score>(docs.get());
            while (docs->next()) {
                if (!score) throw std::runtime_error("missing IResearch scorer");
                float value;
                (*score)(&value);
                if (heap.size() == size_t(k)) {
                    if (value <= heap.front().first) continue;
                    std::pop_heap(heap.begin(), heap.end(), best);
                    heap.pop_back();
                }
                heap.emplace_back(value, docs->value() - irs::doc_limits::min());
                std::push_heap(heap.begin(), heap.end(), best);
                if (!exhaustive && heap.size() == size_t(k)) score->Min(heap.front().first);
            }
        }
        std::sort_heap(heap.begin(), heap.end(), best);
        int n = 0;
        for (auto const& [score, id] : heap) {
            out[2*n] = id;
            out[2*n+1] = score;
            ++n;
        }
        return n;
    }
};
#include "bridge.inc"
