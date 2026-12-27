---
displayName: Review requested
triggers:
  - provider: github
    event: pull_request_labeled
    filter:
      labels:
        all: [ready-for-review]
---
A person with write access asked for this review.
