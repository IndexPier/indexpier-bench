**참고 문헌과 적용 범위 · 2026-12-19 확인**

논문에서 가져온 아이디어와 IndexPier에서 직접 바꿔 본 부분을 구분한다. 이 저장소의 시간과 용량은 로컬 실험값이다. 동일한 이름의 논문 구현을 재현했거나 새 알고리즘을 발명했다는 뜻은 없다.

**후보 검색과 충돌 · 실험 A**

- Timo Bingmann 외, COBS: a Compact Bit-Sliced Signature Index, 2019, 비트 슬라이스 서명 설명. https://arxiv.org/abs/1905.09624
  문서별 필터에서 같은 위치의 비트를 모으면 질의에 필요한 열만 읽을 수 있다. IndexPier는 한 그룹 안에서 이 매핑을 공유하고 위치별 비트 열을 교집합한다. COBS의 생물정보학 검색 과제와 여기의 파일 단어 일치 과제는 평가 기준이 다르다.
- Gaurav Gupta 외, RAMBO: Repeated And Merged BloOm Filter for Ultra-fast Multiple Set Membership Testing, 2019 초판, 2020 개정. https://arxiv.org/abs/1910.02611
  반복된 표에서 집합을 다르게 묶는다는 점이 충돌 분산을 생각한 계기다. 여기서는 각 문서를 한 그룹에 한 번만 저장하고 그룹마다 해시 입력을 바꾼다. 논문의 반복 표, 공간 분석과 확률 보장을 적용하지 않는다.

**빈도와 오탐 · 실험 B**

- Christos Faloutsos, Stavros Christodoulakis, Design of a Signature File Method that Accounts for Non-Uniform Occurrence and Query Frequencies, VLDB 1985, 특히 166~167쪽. https://www.vldb.org/conf/1985/P165.PDF
  문서에 등장하는 빈도와 사용자가 찾는 빈도를 구별하고 단어별 할당 비트를 다르게 하는 접근이다. 여기서는 사용자 로그를 쓰지 않고 문서 빈도 표본만으로 단어를 고른다. 검색 빈도까지 고려한 최적화는 검증하지 않았다.
- Bob Goodwin 외, BitFunnel: Revisiting Signatures for Search, SIGIR 2017, 4.2절 Frequency Conscious Signatures. https://www.microsoft.com/en-us/research/publication/bitfunnel-revisiting-signatures-search/ 원문 https://danluu.com/bitfunnel-sigir.pdf
  단어에 따라 신호의 크기가 달라질 때 동일한 개수의 해시를 일괄 적용하는 문제를 다룬다. 고빈도어는 전용 열에, 나머지는 공용 열에 넣는 단순한 두 가지 처리 방식을 실험했다. 여러 단계의 행 배치와 검색 랭킹은 구현하지 않았다.

**정확한 역색인과 비교**

- Justin Zobel, Alistair Moffat, Kotagiri Ramamohanarao, Inverted Files Versus Signature Files for Text Indexing, ACM TODS 1998. https://people.eng.unimelb.edu.au/jzobel/fulltext/acmtods98.pdf
  논문은 텍스트 검색의 역색인과 서명 파일을 공간, 질의 시간, 기능으로 비교하고 합성 데이터 의존을 경고한다. 이를 반영해 FTS5가 저장하는 부가 정보를 맞춘 비교와 실제 한국어 문단 검증을 준비했다.
- Samy Chambi, Daniel Lemire, Owen Kaser, Robert Godin, Better bitmap performance with Roaring bitmaps, 2014 프리프린트. https://arxiv.org/abs/1402.6407
  65,536개 정수 범위에서 4,096개 이하를 정렬 배열로, 그보다 많으면 비트맵으로 표현하는 공간 선택 원리를 참고했다. 이 실험의 분기 기준은 인코딩 후 바이트 수다. Roaring의 컨테이너, SIMD 구현이나 직렬화 포맷과 호환되지 않는다.
- SQLite FTS5 공식 문서 4.5, 4.6절. https://www.sqlite.org/fts5.html#the_columnsize_option 및 https://www.sqlite.org/fts5.html#the_detail_option
  단일 단어에서 문서 ID만 반환할 때 문서 길이 표와 단어 위치를 생략한 설정도 비교에 포함할 수 있다. 위치가 필요한 구문 검색, 근접 검색, 원문 강조, 관련도 순 정렬과 비용을 같다고 보지 않는다.

**외부 데이터**

- Seungyoung Lim, Myungji Kim, Jooyoul Lee, KorQuAD1.0: Korean QA Dataset for Machine Reading Comprehension, 2019. https://arxiv.org/abs/1909.07005
- LG CNS, KorQuAD 1.0 공식 한국어 배포 페이지. https://korquad.github.io/category/1.0_KOR.html
  공식 배포 표기는 CC BY-ND 2.0 KR이다. 공식 JSON의 문단만 로컬 입력으로 사용한다. 원문, 변환 본문, 색인, 검색어 문자열은 저장소에 싣지 않는다. 질의응답 벤치마크의 정답 점수를 계산하지 않는다.

**문서 번호 압축**

- Falk Scholer, Hugh E. Williams, John Yiannis, Justin Zobel, Compression of Inverted Indexes For Fast Query Evaluation, SIGIR 2002. https://people.inf.elte.hu/kiss/cikkek/095%20Compression%20of%20inverted%20indexes%20%288%20oldal%29.pdf
- Christopher D. Manning, Prabhakar Raghavan, Hinrich Schütze, Introduction to Information Retrieval, 5.3절, Variable byte codes. https://nlp.stanford.edu/IR-book/html/htmledition/variable-byte-codes-1.html
  정렬된 문서 번호의 차이를 가변 바이트로 기록하는 방법을 참고했다. 구현은 낮은 7비트부터 쓰고 다음 바이트가 있으면 최상위 비트를 켠다. 교재의 비트 표기와 바이트 순서가 다르므로 해당 예제의 바이트열을 직접 읽지는 않는다.

**문서 크기와 사전 공간**

- Bingmann 외, COBS 2장. https://arxiv.org/pdf/1905.09624
  문서 크기로 정렬해서 비슷한 크기의 문서끼리 하위 색인을 구성한다. 실제 문서에서는 단어 수가 다른 문서를 같은 폭의 서명으로 처리할 때 오탐이 어디서 생기는지 확인할 근거다.
- Manning 외, Introduction to Information Retrieval, Blocked storage. https://nlp.stanford.edu/IR-book/html/htmledition/blocked-storage-1.html
  단어를 정렬한 사전에서 블록별로 오프셋을 두고 이웃한 단어의 공통 접두사를 생략할 수 있다. 개별 단어에 필요한 포인터 공간과 검색 중 추가로 읽어야 하는 단어 수를 함께 비교할 필요가 있다.

**해시 수와 문서당 공간**

- Burton H. Bloom, Space/Time Trade-offs in Hash Coding with Allowable Errors, Communications of the ACM 1970. https://pages.cs.wisc.edu/~markhill/restricted/cacm70_bloom.pdf
- Andrei Broder, Michael Mitzenmacher, Network Applications of Bloom Filters: A Survey, 2절. https://graphics.stanford.edu/courses/cs321/Private/Readings/bloomfilters.pdf
  원소 n개에 m비트, 해시 k개를 쓰면 독립적이고 균등한 해시라는 근사에서 오탐률은 (1 − exp(−kn/m))ᵏ이며 이를 줄이는 실수 k는 (m/n) ln 2다. 이 근사로 문서 길이 구간마다 탐색할 정수 k를 정한다. 실제 한국어의 반복과 조건부 질의 분포 때문에 예측과 관측을 따로 기록한다.
