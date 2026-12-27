---
triggers:
  - provider: github
    event: issue_labeled
    filter:
      repos: [acme/shop]
      labels:
        all: [bug, ready-for-agent]
---
This issue describes the bug.
