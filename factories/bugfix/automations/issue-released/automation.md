---
displayName: Bug released
triggers:
  - provider: github
    event: issue_labeled
    filter:
      labels:
        all: [bug, ready-for-agent]
---
A person with write access asked for this bug to be fixed.
