---
triggers:
  - provider: github
    event: issue_labeled
    filter:
      repos: [acme/shop]
      labels:
        all: [bug, ready-for-factory]
---
Fix the bug that this issue describes.
