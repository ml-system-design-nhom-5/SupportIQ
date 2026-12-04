# research

`eval/research/` keeps the two research runs of 2026-12-01 that compared context masking with Window Voting for long messages to the intent model. They are the source of the numbers in [Implementation, Why Window Voting](../../docs/architecture/implementation.md#why-window-voting) and of the evaluation of the [Window Voting design](../../docs/design/window-voting.md). Nothing here is served or run by CI.

The runs lived in a root `experiments/` folder that was never committed and was removed from the working tree on 2026-12-02. They are restored here unchanged, without the files listed in [Not restored](#not-restored).

## Layout

| Path | Holds |
|---|---|
| [`adaptive_context_masking/`](adaptive_context_masking/README.md) | The first run: the masking methods, the frozen 240-message challenge set (ACM-240) in `frozen_dataset/`, the scripts, the result files, and the reports `context_masking_research.md` and `context_masking_recommendation.md` |
| [`longtail/`](longtail/) | The second run: the long-tail set in `unseen/`, the hard set in `hard/`, the scripts that compared every method with Window Voting, and the printed results in `results/*.txt` |

Each set keeps its checksum: `frozen_dataset/dataset_manifest.json`, `longtail/unseen/sha256`, and `longtail/hard/*.sha256`.

## Known limits

- The scripts do not run as restored. They read paths under `experiments/`, and the scripts of `longtail/` import `supportiq_masking_eval`, a package of `eval/context_masking/` that was never committed. [`adaptive_context_masking/README.md`](adaptive_context_masking/README.md) names that package and `ai-service/app/intent/domain/context_masking/`; neither exists on `main`.
- The two runs hold different implementations of `conservative_discourse`. `adaptive_context_masking/research_candidates.py` scored 61.7% on ACM-240; `longtail` called the one in `supportiq_masking_eval` and printed 43.8% (`longtail/results/final.txt`). The second implementation is lost, so the gap cannot be traced.
- No script runs from a committed configuration file ([DATA-29](../../docs/rules/data-and-ml.md#experiments-and-reproducibility)), and the sets of `longtail/` have a checksum but no manifest ([DATA-09](../../docs/rules/data-and-ml.md#data-layout)).
- Every set is synthetic, and the method was chosen while looking at them, so none is an independent test set ([DATA-23](../../docs/rules/data-and-ml.md#splits-and-evaluation-protocol)).

## Not restored

The model-probability caches of `longtail/results/` (34 MiB in all) are not in the repository. They can be rebuilt from the scripts and `fit3-v19`.

| File | SHA-256 |
|---|---|
| `dev.pkl` | `e009352fa9659fec43c29008377a24575dd4be5bfbff1835bb225e9beec9e8fc` |
| `probe.pkl` | `e6ca3dc97a7a73bfcc1e34a782f4fb58ec3905d4adac77db0abc9778fa7ba2fe` |
| `sparse.pkl` | `4445eb3dde736e933c75e6d2ea931c27d27451c23ddb20094782fb48cb9b68cf` |
