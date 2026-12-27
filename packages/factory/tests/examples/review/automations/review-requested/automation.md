---
displayName: Review requested
triggers:
  - provider: github
    event: pull_request_labeled
    filter:
      labels:
        all: [ready-for-review]
---
Review this pull request at the commit that was released.
