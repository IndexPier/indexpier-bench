import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.ArrayList;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.DocValues;
import org.apache.lucene.index.NumericDocValues;
import org.apache.lucene.index.ReaderUtil;
import org.apache.lucene.index.Term;
import org.apache.lucene.search.BooleanClause;
import org.apache.lucene.search.BooleanQuery;
import org.apache.lucene.search.IndexSearcher;
import org.apache.lucene.search.ScoreDoc;
import org.apache.lucene.search.TermQuery;
import org.apache.lucene.search.TopScoreDocCollectorManager;
import org.apache.lucene.store.FSDirectory;

/** Sensitivity check. Time just the Java search for the same verified results. */
public final class LuceneProbe {
    record Request(String terms, String ids) {}

    static long search(IndexSearcher searcher, Request request, int k, boolean verify)
            throws Exception {
        var builder = new BooleanQuery.Builder();
        for (var term : request.terms.split(" ")) {
            if (!term.isEmpty()) {
                builder.add(new TermQuery(new Term("body", term)), BooleanClause.Occur.SHOULD);
            }
        }
        var query = builder.build();
        var collector = new TopScoreDocCollectorManager(k, 0);
        long start = System.nanoTime();
        ScoreDoc[] hits = searcher.search(query, collector).scoreDocs;
        long elapsed = System.nanoTime() - start;
        if (verify) {
            var leaves = searcher.getIndexReader().leaves();
            var ids = new java.util.StringJoiner(",");
            for (ScoreDoc hit : hits) {
                var leaf = leaves.get(ReaderUtil.subIndex(hit.doc, leaves));
                NumericDocValues field = DocValues.getNumeric(leaf.reader(), "id");
                if (!field.advanceExact(hit.doc - leaf.docBase)) {
                    throw new IllegalStateException("missing ID");
                }
                ids.add(Long.toString(field.longValue()));
            }
            if (!ids.toString().equals(request.ids)) {
                throw new IllegalStateException("Lucene ID mismatch");
            }
        }
        return elapsed;
    }

    public static void main(String[] args) throws Exception {
        int k = Integer.parseInt(args[1]);
        var rows = new ArrayList<Request>();
        var in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        for (String line; (line = in.readLine()) != null;) {
            int tab = line.indexOf('\t');
            rows.add(new Request(line.substring(0, tab), line.substring(tab + 1)));
        }
        try (var dir = FSDirectory.open(Path.of(args[0])); var reader = DirectoryReader.open(dir)) {
            var searcher = new IndexSearcher(reader);
            searcher.setQueryCache(null);
            for (int i = 0; i < Math.max(4096, rows.size()); ++i) {
                search(searcher, rows.get(i % rows.size()), k, false);
            }
            long[] times = new long[rows.size()];
            for (int i = 0; i < rows.size(); ++i) times[i] = search(searcher, rows.get(i), k, true);
            for (long t : times) System.out.println(t);
        }
    }
}
