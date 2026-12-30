---
displayName: Feature released
triggers:
  - provider: github
    event: issue_labeled
    filter:
      labels:
        all: [enhancement, ready-for-factory]
---
A person with write access asked for this feature to be built, as its acceptance criteria say.
