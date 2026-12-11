# Checkpoint discovery and run identity

Atlas indexes training artifacts under the authenticated user's SSH identity. It does not require a fixed project name, a username-shaped workspace directory, or a single checkpoint format. Indexing reads directory entries and bounded metadata; it never unpickles a training object or loads tensor contents.

## Discovery inputs

- The user's home and account directories under the configured storage roots, plus top-level directory aliases owned by the same UID.
- The union of the user's GPU-job working directories and standard-output locations in Slurm accounting. Bounded batches of output logs and submission scripts rotate through the history.
- Literal output paths in saved configuration, JSON metadata, YAML, shell scripts and Slurm output. Scripts are inspected as text, never executed; unresolved shell expressions are not expanded.
- User-registered output directories and earlier path-search entries.

Symbolic links resolve to a canonical physical path. A visited set prevents cycles and duplicate traversal. `/nfs/datasets` is the shared NAS root; no individual username is embedded in the discovery rules. UID ownership is an entry-point hint, not permission to read another user's files. Automatic candidates must belong to the collecting UID. Shared artifacts that belong to a different UID require an explicit ownership policy rather than automatic reassignment.

## Format recognition

The structural adapters cover Hugging Face safetensors/bin checkpoints, HF FSDP `pytorch_model_fsdp_*` payloads, RLinf actor/DCP layouts, PyTorch DCP/Megatron iteration directories, Orbax numeric checkpoints, and single-file epoch/best/last/EMA checkpoints. A directory name alone is insufficient. Single files require training metadata or a corroborating epoch series inside a checkpoint collection.

Test fixtures, smoke/contract/probe outputs, pretrained caches, metrics, latent tensors and diagnostic outputs are excluded from the training inventory. Unknown formats are not treated as verified checkpoints. Discovery establishes that an artifact is structurally recognizable, **not** that it is a complete or checksum-verified backup.

Some native formats are catalog-only: the existing transfer adapters accept their supported HF-style checkpoint directories. Native DCP, Orbax and single-file artifacts expose their format and path without offering an incompatible transfer or cleanup operation. Existing NAS checksum verification remains a prerequisite for local cleanup.

## Identity and replicas

A training run can have multiple Slurm submissions, multiple saved checkpoints, and several storage locations or representations. Physical aliases collapse to a single location. Explicit Atlas run UUIDs, saved effective `output_dir` metadata, and transfer-source receipts provide provenance for cross-location association. Experiment basenames or step numbers alone never establish shared identity.

Within a known run, numeric checkpoint steps identify saved checkpoints. Named best/last/EMA files remain distinct when no saved step is available. The final-model directory and a saved checkpoint at the same recorded step share a catalog entry. Native and exported locations remain visible as additional representations; association does not confer backup verification.

Backups/exports without provenance, and ambiguous same-name remote copies, appear under **Replica attribution pending** rather than inflating the training-task count. Historical files are never renamed, moved or deleted by discovery.

## Optional registration at submission or checkpoint-save time

Existing jobs are discovered without changing their scripts. A launcher can also register its actual output directory to make identity explicit:

```sh
mkdir -p "$OUTPUT_DIR"
python3 /workspace/gzqherry/h800-atlas-team/current/checkpoint_discovery.py \
  register "$OUTPUT_DIR" --job-id "$SLURM_JOB_ID"
```

This command writes only to the invoking user's Atlas index. Repeating it for the same output directory preserves the UUID and records additional submission IDs. The output directory must exist and must be readable.

For an intentional continuation or another representation of the **same** run at a different path, pass the UUID returned by the original registration:

```sh
python3 /workspace/gzqherry/h800-atlas-team/current/checkpoint_discovery.py \
  register "$NEW_OUTPUT_DIR" --run-id "$ATLAS_RUN_ID" --job-id "$SLURM_JOB_ID"
```

Independent experiments must receive different UUIDs, even when their configurations or checkpoint numbers match. Registration never marks a replica as checksum-verified.

## Incremental coverage

Discovery persists its traversal frontier in the user's home and limits each advance to approximately three seconds or 1,800 directories. Large directories are paginated. The fallback traversal has a depth limit of 24; saved output paths provide direct entry points for deeper layouts. Known output locations are revisited regularly and completed fallback passes are refreshed after 15 minutes. The resource page advances discovery while open; other catalog consumers also advance it. A closed browser is not a continuously running cluster-wide crawler.

The UI reports pending directories, inaccessible locations, traversal boundaries and unavailable Slurm inputs. A completed bounded pass is not proof that every historical artifact has been found. An unreadable directory is never reported as an empty directory.

## Validation

Run on Linux:

```sh
python3 -B -m unittest -v test_checkpoint_discovery test_nas_mount test_task_metadata
```

The discovery fixtures reproduce the all-user audit's plural output directories, UID aliases, deep job/attempt layouts, NAS symlinks, FSDP/DCP/Orbax structures and single-file checkpoints. Regressions cover resumable scans, ownership and permission boundaries, duplicate aliases, explicit run identity, same-name independent experiments, uncertain replicas, final-model duplication, unsafe script expressions, and false-positive test/model-cache files. Resource, metadata and training-chart consumers are checked alongside the scanner.
