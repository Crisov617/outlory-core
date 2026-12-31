# Verify source integrity

Run these checks from trusted reviewed tooling. Do not run a verification
script from an untrusted download just because it includes a checksum.

- Candidate source archive:

      python3 scripts/verify_source.py path/to/private-candidate.zip

- Extracted source or clean checkout (listed files only):

      python3 scripts/verify_source.py /absolute/source-directory

- GitHub Code → Download ZIP, compared against an independently retained
  manifest from the reviewed candidate:

      python3 scripts/verify_source.py /absolute/outlory-main.zip --expected-manifest /absolute/trusted/SHA256SUMS.txt

The ZIP check rejects unsafe paths, duplicates, symlinks, missing/modified
files, and extra files. It supports one top-level wrapper as used by GitHub.
It never extracts or executes ZIP content. The checkout check verifies the
files listed in its manifest; unlisted working files are not inventoried.
Exit 0 means the checked evidence matched; exit 1 is a mismatch; exit 2 is
invalid/unreadable input. The manifest itself is not signed and must be obtained
independently if it is used as a trusted reference.

When preparing a new source snapshot, rebuild the entire allowlisted candidate
and its manifest. Do not merely update mismatching checksums to conceal an
unreviewed file change. The development tree has no committed manifest;
candidate snapshots include one. The candidate workflow requires the
manifest. It verifies the entire tracked file inventory in a Git archive
of HEAD and checks listed files in the checkout.

The portable app builder reads only the nine listed application modules.
Licensed source builds also include LICENSE and NOTICE in the app and kit.
It can refresh its default output at `dist/outlory.pyz`. Explicit output
paths must be new and on a filesystem that supports hard links. Build the
preview and run `scripts/release_smoke.py` from the same reviewed source
in the same build environment. The smoke test compares the bundled files
to a fresh local rebuild before running the demo. Compression differences
between environments may change the bytes.

A Git commit SHA identifies a Git object and is not a published signature.
