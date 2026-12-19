import java.io.IOException;
import java.nio.file.Path;
import java.util.List;
import org.apache.lucene.analysis.TokenStream;
import org.apache.lucene.analysis.tokenattributes.CharTermAttribute;
import org.apache.lucene.document.Document;
import org.apache.lucene.document.Field;
import org.apache.lucene.document.FieldType;
import org.apache.lucene.document.NumericDocValuesField;
import org.apache.lucene.document.StringField;
import org.apache.lucene.index.DirectoryReader;
import org.apache.lucene.index.DocValues;
import org.apache.lucene.index.IndexOptions;
import org.apache.lucene.index.IndexWriter;
import org.apache.lucene.index.IndexWriterConfig;
import org.apache.lucene.index.LeafReaderContext;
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

/** In-process Lucene control for live_compare.py. The caller supplies the analyzed terms. */
public final class LiveLucene implements AutoCloseable {
    private static final FieldType BODY = new FieldType();
    static {
        BODY.setIndexOptions(IndexOptions.DOCS_AND_FREQS);
        BODY.setTokenized(true);
        BODY.freeze();
    }

    private static final class Terms extends TokenStream {
        private final CharTermAttribute term = addAttribute(CharTermAttribute.class);
        private final String line;
        private int offset;
        Terms(String line) { this.line = line; }
        @Override public void reset() throws IOException { super.reset(); offset = 0; }
        @Override public boolean incrementToken() {
            if (offset >= line.length()) return false;
            clearAttributes();
            int end = line.indexOf(' ', offset);
            if (end < 0) end = line.length();
            term.append(line, offset, end);
            offset = end + 1;
            return true;
        }
    }

    private final FSDirectory dir;
    private final IndexWriter writer;
    private DirectoryReader reader;
    private IndexSearcher searcher;

    public LiveLucene(String folder) throws IOException {
        this(folder, false);
    }

    public LiveLucene(String folder, boolean readOnly) throws IOException {
        dir = FSDirectory.open(Path.of(folder));
        if (readOnly) {
            writer = null;
            reader = DirectoryReader.open(dir);
            searcher = new IndexSearcher(reader);
            searcher.setQueryCache(null);
        } else {
            writer = new IndexWriter(dir, new IndexWriterConfig().setOpenMode(IndexWriterConfig.OpenMode.CREATE));
        }
    }

    public void put(int id, String text, boolean replace) throws IOException {
        Document doc = new Document();
        doc.add(new Field("body", new Terms(text), BODY));
        doc.add(new NumericDocValuesField("id", id));
        doc.add(new StringField("key", Integer.toString(id), Field.Store.NO));
        if (replace) writer.updateDocument(new Term("key", Integer.toString(id)), doc);
        else writer.addDocument(doc);
    }

    public void delete(int id) throws IOException {
        writer.deleteDocuments(new Term("key", Integer.toString(id)));
    }

    public void refresh(boolean commit) throws IOException {
        if (commit) writer.commit();
        DirectoryReader next = reader == null ? DirectoryReader.open(writer)
                                              : DirectoryReader.openIfChanged(reader, writer);
        if (next == null) return;
        if (reader != null) reader.close();
        reader = next;
        searcher = new IndexSearcher(reader);
        searcher.setQueryCache(null);
    }

    public int count() { return reader.numDocs(); }

    public double[] rank(String query, int k) throws IOException {
        BooleanQuery.Builder builder = new BooleanQuery.Builder();
        for (String token : query.split(" ")) {
            if (!token.isEmpty()) {
                builder.add(new TermQuery(new Term("body", token)), BooleanClause.Occur.SHOULD);
            }
        }
        ScoreDoc[] hits = searcher.search(builder.build(), new TopScoreDocCollectorManager(k, 0)).scoreDocs;
        double[] out = new double[2 * hits.length];
        List<LeafReaderContext> leaves = reader.leaves();
        // Segment doc IDs can change after edits. Resolve just the returned IDs.
        for (int i = 0; i < hits.length; ++i) {
            int id = hits[i].doc;
            LeafReaderContext leaf = leaves.get(ReaderUtil.subIndex(id, leaves));
            NumericDocValues ids = DocValues.getNumeric(leaf.reader(), "id");
            if (!ids.advanceExact(id - leaf.docBase)) throw new IllegalStateException("missing ID");
            out[2*i] = ids.longValue();
            out[2*i+1] = hits[i].score;
        }
        return out;
    }

    @Override public void close() throws IOException {
        try (dir; writer) {
            if (reader != null) reader.close();
        }
    }
}
