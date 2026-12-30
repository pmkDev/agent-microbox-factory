Review the tests for the acceptance criteria, before anybody builds the feature.

1. Take the criteria one by one. Imagine a feature that gets this criterion wrong, or does it only for the values in the test: does a test fail?
2. Read what each test calls. Does it reach the place where the behaviour is to be, or does it fail before that for another reason?
3. Look for what the tests ask for and no criterion does, such as a name, a wording or an order. Whoever builds the feature has to do it.
4. Read each shell and each changed test in the patch.

Say in each finding which criterion it is about, and which wrong feature would pass.
