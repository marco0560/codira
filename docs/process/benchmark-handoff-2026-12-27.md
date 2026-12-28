# Handoff: risultati benchmark Codira e goal di completamento

Aggiornato il 28 dicembre 2026 dopo la conclusione dell'analyzer. Questo documento integra i risultati terminali e mantiene esplicite le analisi ancora necessarie. Repository: `/home/marco/Personalia/Progetti/Software/Python/codira`, branch `main`, HEAD osservato `ca5df967879f16e46698fab62456c8e1c73c9826`. All'ispezione erano presenti modifiche preesistenti a `tests/test_test_material_benchmark_runner.py` e il file non tracciato `scripts/launch_campaign`: preservarle e verificarne lo stato prima di operare.

## Goal per la nuova conversazione

Completa l'analisi dei benchmark paired, stress e analyzer identificati sotto, approfondendo l'esito finale dell'analyzer e le evidenze grezze. Produci un rapporto riproducibile con bug, differenze di velocità, problemi operativi e piano di correzione ordinato per priorità. Per ciascuna proposta indica evidenza, ipotesi, prova discriminante, criteri di accettazione e dipendenze; distingui i difetti dimostrati dalle ipotesi e dai limiti di misurazione. Non implementare automaticamente scelte materiali sul prodotto o lanciare campagne costose: presenta il piano per approvazione. Non rilanciare campagne senza autorizzazione; preserva run, log, receipt e modifiche preesistenti.

### Criteri misurabili di completamento del goal

1. Inventaria **tutte e tre** le campagne correnti: manifest, run ID, commit e fingerprint runtime effettivi, identità dei componenti, corpus e revisioni, host e limiti, pianificato/eseguito/escluso, stato e codici di uscita del runner e di `tee`. Riconcilia ogni differenza con i log; non dedurre un exit code da un processo assente.
2. Per **ogni** stage fallito, parziale, vuoto o escluso del riepilogo finale, assegna una categoria motivata e collegata alle evidenze, usando la matrice di responsabilità seguente; raggruppa i sintomi propagati dalla stessa causa e riporta sia numero di stage sia numero di cause/file distinti, senza confonderli. Individua dati mancanti e copertura valida supportata effettiva. Se non è possibile classificare un elemento, registralo esplicitamente come sconosciuto con la verifica successiva.
3. Per ogni coppia confrontabile SQLite/DuckDB e ogni operazione disponibile (`index-full`, incrementale, embeddings, `ctx`, `sym`, `calls`, `refs`, `emb`, `arch`), riporta numero di coppie valide, mediana del rapporto DuckDB/SQLite, dispersione e singoli casi rilevanti; dichiara campioni, timeout, esclusioni e differenze di copertura. Se non esistono coppie comparabili, indica N=0 e perché. Identifica separatamente backend strutturale, vector store, motore embedding e indice di similarità. Non attribuire causalità a differenze di configurazione o a singole osservazioni.
4. Riconcilia i problemi storici LLVM CSV, memoria, query lente, reindex inatteso e copertura con le nuove prove: per ciascuno stato **risolto e verificato / migliorato ma non qualificato / ancora osservato / non verificabile**, con percorso e stage precisi. Verifica in particolare indicizzazione LLVM DuckDB completa, rollback, copertura e limite memoria; un comando riuscito con copertura parziale non prova copertura completa.
5. Definisci per ogni intervento proposto un test di regressione verificabile, un confronto pre/post a parità di input e componenti, una metrica con baseline misurata e soglia giustificata, o dichiara che la soglia è da concordare quando manca la baseline. Prevedi `codira audit`, documentazione e una campagna controllata; considera il peso relativo orientativo full/incrementale/letture frequenti 1/3/20. Mantieni separata l'analisi dei vector store.
6. Consegna un rapporto aggiornato e un elenco prioritizzato con dipendenze, rischio, risultati attesi e prove necessarie; segnala esplicitamente ciò che rimane sconosciuto. Le verifiche richieste dal repository si applicano a eventuali modifiche approvate; la sola analisi documentale non dimostra un fix.

## Campagne recenti: evidenza terminale

I percorsi sotto sono relativi alla radice del repository. I riepiloghi contano stage, non bug indipendenti. `complete=false` e copertura incompleta non equivalgono a un passaggio pieno, anche con zero comandi falliti.

| Campagna | Run e sorgenti | Esito osservato |
| --- | --- | --- |
| Paired fresh | `.artifacts/benchmarks/test-material/reliability-paired-20261210-r1/runs/fresh-paired-20261211-r1/summary.json`; manifest nella directory padre `reliability-paired-20261210-r1/manifest.json`; receipt `operator-20261211-fresh-paired-r1/` | Esecuzione completa, exit runner **2**, tee **0**; 692 risultati, 0 failed, 202 partial inclusi 14 partial-empty, 48 empty, 6 excluded. `valid_supported_source_coverage_complete=false`. |
| Stress | `.artifacts/benchmarks/test-material/reliability-stress-20261210-r1/runs/reliability-stress-20261210-r1/summary.json`; manifest nella directory padre; receipt `operator-20261210-stress-r3/` | Esecuzione completa, exit runner **2**, tee **0**; 1.918 risultati, 0 failed, 793 partial, 102 empty, 14 excluded. Copertura valida supportata incompleta. |
| Analyzer | `.artifacts/benchmarks/test-material/reliability-analyzer-20261210-r1/manifest.json`, run `runs/reliability-analyzer-20261210-r1/`, log `.artifacts/benchmarks/test-material/operator-20261210-analyzer-r1/run.log` | Terminato il 28 dicembre alle 02:26; runner **2**, tee **0**. Esecuzione completa, copertura incompleta: 1.144 risultati, 0 failed, 252 partial (20 partial-empty), 140 empty, 8 excluded. Tutti i 72 full-index sono parziali; vedere analisi sotto. |

Il precedente tentativo paired `operator-20261210-paired-r1/` riporta runner exit 1 e tee 0: conservarlo e ricostruire il motivo prima di usarlo come confronto. Le identità non sono intercambiabili; il paired fresh usa un runtime isolato sotto `runtime-reliability-20261211-r1/`, mentre lo stress osservato usa `.venv`: verificare i rispettivi receipt e fingerprint, non assumere identità runtime sulla base dei nomi.

### Confronto preliminare delle letture

Dai due summary terminali, per ONNX/exact, per ciascuna coppia di repository con almeno un campione `timing_valid=true` e `usable=true` su entrambi i lati, è stata calcolata la mediana dei rapporti tra le mediane dei campioni per stage. Questi sono **confronti descrittivi delle configurazioni**, con copertura spesso parziale; non verificano parità semantica o isolamento del backend e non includono intervalli di confidenza. N differisce perché alcuni risultati non hanno campioni idonei. Ricalcolare e approfondire, inclusi casi esclusi e dispersione, nel rapporto finale.

| Campagna | N | ctx | sym | calls | refs | emb |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Paired fresh | 10 | 0,590 | 1,011 | 1,052 | 1,019 | 0,630 |
| Stress | 7 | 0,595 | 1,069 | 1,018 | 1,009 | 0,587 |

Rapporto = tempo DuckDB / tempo SQLite; meno di 1 favorisce la configurazione DuckDB. I manifest specificano SQLite strutturale + vector store SQLite contro DuckDB strutturale + vector store DuckDB, entrambi ONNX/exact. I profili FAISS sono ulteriormente confusi: `sqlite-onnx-faiss-flat` usa vector store DuckDB e flat; `duckdb-onnx-faiss-hnsw` usa vector store SQLite e HNSW. Non usare quei nomi come prova di confronto isolato.

## Evidenza storica e questioni da riconciliare

Fonti principali: `docs/process/stress-test-and-analyzer-test-analysis-2026-11-28.md`, `docs/process/benchmark-reliability-2026-11-27-ledger.md`, `docs/process/stress-paired-reliability-followup-2026-12-10.md`. I risultati del 28 novembre usano Codira 2.5.3, `e03e734`, Gentoo i7-8700K, 12 CPU logiche, Python 3.13.13 e limite 32 GiB; non sono una graduatoria universale.

- Stress storico: 6 stage failed, 1.468 partial, 14 excluded; analyzer storico: 1 failed, 979 partial, 6 excluded. DuckDB falliva l'import CSV delle relazioni LLVM; il batch originale non fu conservato. Il ledger documenta una correzione CRLF verificata su un riproduttore minimo e una riga reale conservata, ma non dimostra che il batch originale fosse identico. Verificare i nuovi stage LLVM prima di dichiarare la correzione qualificata.
- Analyzer storico: mediana full-index strutturale DuckDB/SQLite 1,09 su 35 coppie; stress storico ONNX/exact: full 1,22, embeddings 1,04, ctx 0,50, sym 1,09, calls 1,04, refs 1,10, emb 0,44 su 11 coppie. Campioni singoli e copertura perlopiù parziale; LLVM escluso dal confronto full per fallimento DuckDB.
- Due `arch` SQLite su LLVM raggiunsero timeout 300 s; `symlist` 432 s includeva reindex e non è una latenza query valida. Il filtro dei dati arch mostrò in una prova diagnostica 2.479.599 righe in 24,03 s contro 7.767 in 0,38 s, con ordine della cache confondente. La causa del reindex storico non è stata riprodotta: cercare evidenza diretta e misurare separatamente query e indicizzazione.
- Nella campagna precedente a `f2e3578`, stress fu ucciso al limite 32 GiB RAM / 4 GiB swap con 46/72 full-index conservati; la paired finì con exit 2 e copertura incompleta. L'esperimento DuckDB su 566 file non dimostrò un risparmio di memoria sostanziale né qualificò LLVM intero. I miglioramenti alla ricostruzione paginata e i test sintetici non provano il fit a scala completa. Rileggere le nuove misure prima di dichiarare il problema risolto.
- Nello stress recente tutti i 72 full-index risultavano parziali; quelli LLVM ONNX SQLite e DuckDB terminarono con exit 0 senza riprodurre il precedente crash CSV, ma con `timing_valid=false`: non provano copertura completa né consentono un confronto valido dei tempi di indicizzazione.
- Coverage issue, file falliti e stage parziali sono misure diverse. Nell'osservazione LLVM citata dal follow-up: 77.340 file tentati, 14 falliti, 48.732 issue; conteggi di include e parser recovery si sovrappongono. Distinguere fixture volutamente invalide, formati fuori scope, effettivi difetti e fatti mancanti; conservare evidenza e segnalazione delle eccezioni verificate.

## Responsabilità della copertura incompleta

Classificare ogni causa distinta, con numero di file e stage interessati, prova e grado di certezza. La responsabilità riguarda la causa concreta, non la sola etichetta dell'errore:

| Categoria | Esempi e prova richiesta | Esito e intervento |
| --- | --- | --- |
| Benchmark / ambiente | Checkout incompleto, submodule o sorgenti generati non preparati, dipendenze disponibili ma omesse, configurazione dei percorsi include errata, timeout o diagnostica del runner; confrontare manifest, revisione, preparazione e comando effettivo con i requisiti documentati del corpus. | Correggere preparazione, configurazione o misurazione e ripetere la porzione interessata. Non attribuire a Codira un input non preparato correttamente. |
| Codira | File valido e disponibile nel perimetro supportato che viene perso, analizzato erroneamente o classificato in modo scorretto con configurazione corretta; dimostrare con riproduzione minima, fatti attesi e risultato effettivo. | Proporre correzione e test di regressione; mantenere parziale finché non qualificato. |
| Repository / corpus | Fixture volutamente invalide o riferimenti a header non presenti nella revisione e non forniti dalla procedura di preparazione prevista. Per gli include C verificare anche dipendenze esterne, generazione, submodule, piattaforma e configurazione del build: assenza dal solo checkout non prova un difetto del repository. | Documentare l'origine e se l'assenza è intenzionale, dipendenza esterna prevista o difetto del corpus. Non attribuirla automaticamente a Codira; distinguere qualità del corpus e preparazione mancata. |
| Fuori perimetro dichiarato | Formati o file effettivamente esclusi dalle regole attive, con inventario completo e policy verificabile. | Riportare il dato visibile separatamente dalla copertura dei sorgenti validi supportati, senza cancellare issue grezze. |
| Mista o non determinata | Evidenza insufficiente o più concause, per esempio include mancante e configurazione non verificata. | Esplicitare le possibili responsabilità e il prossimo controllo; non assegnare una causa per supposizione. |

Per ogni campagna presentare una tabella con conteggi per categoria, denominatore, file e repository distinti, stage a valle e sovrapposizioni; evitare di sommare categorie non mutuamente esclusive senza deduplicazione. Mostrare separatamente la copertura grezza e quella dei sorgenti validi supportati secondo policy verificabile: non trasformare un'assenza in successo né nascondere le limitazioni. Campionare e verificare ogni famiglia di cause, e classificare singolarmente tutti gli elementi non riconducibili con evidenza a una regola comune.

## Analyzer del 28 dicembre: risultato terminale e findings

La fonte è `.artifacts/benchmarks/test-material/reliability-analyzer-20261210-r1/`: `manifest.json` e `runs/reliability-analyzer-20261210-r1/{summary.json,identity.json,admission-identity.json,stages/}`. Log e ricevute sono in `.artifacts/benchmarks/test-material/operator-20261210-analyzer-r1/{run.log,run.exit,tee.exit}`. Il log termina allo step 1136 alle 02:26:14; il summary contiene 1.144 risultati, inclusi risultati registrati oltre agli step numerati nel log. Runner 2, tee 0; `execution_complete=true`, ma `complete`, `coverage_complete` e `valid_supported_source_coverage_complete` sono false. Risultati: 744 passed, 232 partial, 20 partial-empty, 140 empty, 8 excluded, 0 failed. Gli 8 excluded sono indici incrementali di Prometheus, Django, CPython e LLVM su entrambi i backend: il runner non ritenta automaticamente fallimenti deterministici invariati. Sono una limitazione del programma di esecuzione, non 8 nuovi bug.

Il manifest dichiara 36 repository e due profili puramente strutturali SQLite e DuckDB, senza embeddings; commit registrato `ca5df967879f16e46698fab62456c8e1c73c9826`, Codira distribuzione/generato 2.5.4 coerenti, Python 3.13.13, Gentoo Linux, i7-8700K, 12 CPU logiche, cgroup 32.768 MiB RAM e 4.096 MiB swap. La SHA-256 del manifest in identity e admission identity coincide (`3fb1e42658b2d0137912e7ddb4b8f23d2576d99ab57ef63db93686f931faa1bb`); la differenza osservata nelle identità è `model_assets` assente/null all'ammissione e lista vuota finale. Non confondere tale riscontro con una prova che nessun file sia stato modificato e ripristinato tra snapshot.

Tutti i **72/72** `index-full` sono parziali e i loro campioni hanno `timing_valid=false`: **0 coppie qualificate** per confrontare i tempi full-index. Analogamente non ci sono coppie temporali valide per l'incrementale. Su LLVM entrambi i full-index terminano con exit 0 e 77.327 file indicizzati su 77.340 tentati, 13 falliti e 48.732 issue; DuckDB non riproduce il vecchio crash CSV in questo run. Il completamento del comando dimostra che questo workload è passato attraverso quel punto sotto i limiti impostati, non che rollback o copertura completa siano qualificati. I 48.732 sono issue, non file o difetti distinti. `arch` LLVM restituisce exit 0 dopo 324,64 s SQLite e 325,79 s DuckDB, ma entrambi i campioni sono invalidi per il confronto e non stabiliscono che il precedente problema di reindex sia risolto. Memoria rilevata tramite `wait4` non equivale al picco simultaneo cgroup.

### Letture strutturali: confronti descrittivi

Metodo riproducibile: associare per repository `sqlite-structural/<repo>/<stage>` e `duckdb-structural/<repo>/<stage>` del summary; includere solo coppie con `comparison_group=out_of_scope_policy` e almeno un campione `timing_valid=true` e `usable=true` per lato; escludere dalla tabella la diversa coorte `expected_invalid_fixture_policy`; calcolare la mediana dei tempi per lato e quindi mediana e intervallo dei rapporti DuckDB/SQLite. Sotto è mostrato il range minimo–massimo dei rapporti, non un intervallo di confidenza. Valori inferiori a 1 indicano DuckDB più rapido. I full-index sono tutti parziali: le policy qualificano alcune letture, ma non dimostrano parità semantica dei risultati, né completezza globale o prestazioni generali. Nessun giudizio di correttezza degli output è incluso nel confronto.

| Operazione | Coppie N | Mediana | Min–max |
| --- | ---: | ---: | ---: |
| `index-full`, `index-incremental` | 0 ciascuna | — | tempi non qualificati |
| `symlist` | 31 | 1,059 | 0,297–1,200 |
| `cov` | 21 | 1,086 | 0,862–1,378 |
| `audit` | 31 | 1,056 | 0,865–1,334 |
| `ctx` | 31 | 1,131 | 0,940–1,877 |
| `ctx-prompt` | 31 | 1,195 | 0,891–1,772 |
| `ctx-explain` | 31 | 1,117 | 0,878–1,987 |
| `arch` | 31 | 1,039 | 0,891–1,370 |
| `sym` | 30 | 1,068 | 0,906–1,358 |
| `calls` | 30 | 1,072 | 0,953–1,377 |
| `calls-tree` | 30 | 1,069 | 0,917–1,408 |
| `refs` | 30 | 1,042 | 0,888–1,357 |
| `refs-incoming` | 30 | 1,043 | 0,907–1,418 |

Le esclusioni variano per stage; non trattare gli empty come prova di qualità delle risposte. Esempi di dispersione: `symlist` VictoriaMetrics 0,297 e `ctx` VictoriaMetrics 1,877; verificare contenuto, copertura e condizioni prima di interpretarli come effetti del backend. In questo analyzer non si possono misurare `emb` o vector store. Non trasferire direttamente le mediane ONNX/exact delle altre campagne a questa configurazione strutturale.

### Copertura: classificazione supportata e lavoro residuo

I gruppi del runner sono 146 `complete_index` (solo workspace/config e capability, **non** full-index), 24 `expected_invalid_fixture_policy`, 714 `out_of_scope_policy`, 252 `partial_coverage`; queste sono etichette di stage, non responsabilità né conteggi di file. Il summary elenca inoltre 26 stage nella lista `expected_invalid_fixture_stages`: le due cifre descrivono campi diversi e non vanno sommate. La qualificazione di scope non cancella le issue grezze. Le 252 partial comprendono 72 full, 64 incremental, 28 `cov` e 88 altri stage propagati. Le 20 risposte partial-empty restano incapaci di dimostrare assenza dei fatti cercati.

Il triage riproducibile con `uv run python scripts/triage_test_material_coverage.py --include-findings .artifacts/benchmarks/test-material/reliability-analyzer-20261210-r1/runs/reliability-analyzer-20261210-r1` riporta 133.694 osservazioni ripetute e **59.115 coppie distinte corpus/path** assegnate a una categoria primaria secondo la precedenza dello strumento: 42.852 include capture, 7.783 parser recovery, 7.745 unsupported, 614 conditional coverage, 74 parser syntax errors, 28 failed, 12 callable macro, 6 target-version e 1 ambiguous owner. Questi sono sintomi classificati automaticamente, non responsabilità o bug accertati; i tag diagnostici secondari possono sovrapporsi e le osservazioni si ripetono tra stage e backend. Il triage non costituisce una classificazione individuale definitiva.

- **Fuori scope, esempi verificati:** i file YAML `.github/FUNDING.yml` e `.github/workflows/tests.yml` di `c-inih` figurano come unsupported; il gruppo `out_of_scope_policy` qualifica stage la cui evidenza soddisfa la policy, non tutti i 7.745 path unsupported. La presenza dei file nel corpus e lo scope degli analyzer non bastano da soli a stabilire un difetto del repository o del benchmark.
- **Limiti del parser da approfondire:** il triage segnala recupero sintattico in `c-inih/examples/ini_xmacros.c` e copertura condizionale limitata in `c-postgres/contrib/uuid-ossp/uuid-ossp.c`. Non è stata ancora stabilita la responsabilità tra sintassi/dialetto, preparazione e Codira: servono sorgente, configurazione e risultato atteso.
- **Repository/corpus, caso documentato:** CPython include `Lib/test/tokenizedata/bad_coding.py`, `bad_coding2.py`, `badsyntax_pep3120.py`; il report storico li identifica come input di test invalidi. Sono tre path distinti per repository, osservati su entrambi i backend; non contarli sei volte come cause indipendenti. Django ha fra i due fallimenti `tests/test_runner_apps/tagged/tests_syntax_error.py`; verificare separatamente l'altro JSONL prima di classificarlo.
- **Responsabilità non ancora determinata:** LLVM ha gli stessi 13 file falliti su entrambi i backend, tra cui fixture JSON dai nomi `invalid-syntax.json`, `tu-malformed.json` e `corrupted.json`, `clang/test/Index/compile_commands.json` e `llvm/utils/lit/tests/shtest-encoding.py`. Nomi e collocazione suggeriscono casi negativi, ma non dimostrano individualmente intenzione e causa: esaminare contenuto, test upstream e diagnostica prima di assegnare responsabilità. Lo stesso vale per le 48.732 issue e per gli include non catturati: distinguere header esterni/generati, configurazione benchmark e limiti di Codira.
- **Benchmark/ambiente e Codira:** nessun numero complessivo di file imputabili a una delle due categorie è stato accertato da questa lettura. Non attribuire tutti i parser recovery o gli include mancanti a un singolo responsabile. Servono riproduzione, revisione fissata, build e confronto con configurazione effettiva.

Priorità per il seguito: (1) classificare e deduplicare file falliti e issue per repository, verificando le eccezioni note contro contenuto e diagnostica; (2) stabilire perché i full-index restano non qualificati mentre alcune letture ricadono nelle policy, e se le policy rispecchino i fatti di copertura; (3) riprodurre separatamente reindex e latenza LLVM; (4) solo dopo decidere correzioni e test mirati, verifiche `codira audit` e campagna controllata. Per ogni ipotesi mantenere baseline, criterio misurabile e incertezza: nessuna soglia arbitraria o fix è approvato da questo handoff.

## Metodo e conservazione

Leggere `benchmarks/MANIFEST.md` e `.artifacts/MANIFEST.md`; i run sono identità immutabili. Per ogni conclusione collegare il `summary.json` al `result.json` dello stage, agli stdout/stderr e al manifest/identity; controllare eventuali tentativi multipli. I campioni `wait4` sono massimi RSS del processo e discendenti attesi, non picco simultaneo dell'albero: non confonderli con il picco cgroup. Separare durata totale e tempi diagnostici cumulativi degli embedding. Per misure future controllare freschezza dell'indice, componenti, corpus, commit, versioni, hardware e carico; non confrontare tempi di stage interrotti o query che innescano indicizzazione come latenze valide.
