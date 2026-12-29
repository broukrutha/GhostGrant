# nnU-Net workflow copies

These files come from [MIC-DKFZ/nnUNet](https://github.com/MIC-DKFZ/nnUNet) and belong to its authors.
They are licensed under Apache-2.0, and each folder holds the licence of its own version.

| Folder | Commit | Date |
|---|---|---|
| `v1` | `94300b49e716fae38fe4c9d0ec9e935ee18af071` | 13 April 2026 |
| `v2` | `4e4770b0b0e6d4c4e588b035479c09c09ef90e19` | 24 April 2026 |
| `v3` | `11bd8746fc0626bc6ed3cdf394fd96d789ee6260` | 27 April 2026 |

The copies are unmodified. `experiment.yaml` lists the fingerprint of every file, and a test checks them.
Only the issue workflow and the files it uses are copied. Nothing here runs in this repository, because
GitHub only starts workflows from the top-level `.github/workflows` folder.

When a test repository is built, the action versions in the workflow are frozen to exact commits. That is
the only change made to a workflow, and it is the same for all three versions.
