---
triggers:
  - provider: github
    event: issue_labeled
    filter:
      repos: [acme/shop]
      labels:
        all: [enhancement, ready-for-factory]
---
This issue describes the feature.
