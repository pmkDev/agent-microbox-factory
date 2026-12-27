---
triggers:
  - provider: github
    event: issue_labeled
    filter:
      repos: [acme/shop]
      labels:
        all: [bug, ready-for-agent]
---
Fix the bug that this issue describes.
