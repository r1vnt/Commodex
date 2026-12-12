# Calendar and reference-data rights

Software rights and reference-data rights are separate. No blanket licence to exchange rulebooks, notices, schedules, benchmark methodologies, MIC records or other third-party data is granted here. Public availability and inclusion of a URL do not establish redistribution permission.

| Material | Required treatment |
| --- | --- |
| Raw official documents | Retain original bytes and acquisition metadata outside the distributed package unless redistribution permission is established |
| Normalised or derived records | Preserve source identity, byte hash, applicability and known restrictions; review rights for the intended distribution |
| Source comparisons and expected-date fixtures | Retain the exact source/case scope; a successful comparison does not confer rights |
| Synthetic Commodex fixtures | Label synthetic; no third-party authority is implied and repository software rights remain reserved |
| Backend imports | Retain backend/version/source evidence and applicable upstream terms |

Acquisition metadata uses `redistribution_status`: `unknown`, `restricted` or `permitted`. Unknown is the default. A reviewer must retain evidence supporting a permitted classification; a parser or successful download cannot make that decision automatically.

Raw acquisition outputs normally live under `artifacts/calendar-reference`, outside package data. Do not copy restricted or unknown-rights source documents into `src/` merely to make an example self-contained. Check the built wheel and source distribution for unintended material before external distribution.

The [coverage manifest](src/commodex/core/calendar/reference_data/manifests/coverage.json) records supported source scope, not a data licence. Source verification and rights review are independent requirements. A full source-by-source redistribution clearance is still pending.
