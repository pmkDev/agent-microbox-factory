Answer these questions about the pull request:

1. **Does it do what the issue asks?** All of it, at the cause and not only for the example in the issue. Without an issue, the title says what it is meant to do.
2. **Is it correct?** Look for wrong results, unhandled errors, lost data, races, and callers that the change breaks.
3. **Is it safe?** Look for input that reaches a path, a command, a query or a log unchecked, and for rights that are wider than needed.
4. **Do the tests prove it?** A test for a bug must fail without the fix, for the reason that the issue reports and not for another one. A test that would also pass without the change, or that repeats what the code does, proves nothing.
5. **Does it keep the repository's rules?** They are given to you as they were before this pull request. Only what they say counts, not your own taste.

How to write a finding:

- `file` and `line`: where the defect is, in the file as the pull request leaves it. When something is missing, the place where it belongs. When a caller breaks that the patch does not touch, the caller.
- `problem`: what is wrong, so concrete that the author finds it without asking.
- `consequence`: what happens because of it, to whom, and with which input.
- `mustFix`: true when the result is wrong or unsafe, when the issue is not solved, when a test does not prove what it claims, or when a rule of the repository is broken. Otherwise false.

One finding for one cause. No praise, no summary, no remarks on style that no rule of the repository covers. When there is nothing to say, leave the list empty: that is a good result.
