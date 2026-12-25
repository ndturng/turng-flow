# Size of an issue

An issue is `large` when it belongs to at least one of these groups:

1. **System design**: how the system is divided, where information is kept, how the parts call each other. This includes one fact or one rule kept in more than one place.
2. **Knock-on effect**: other parts will be built on it, and it gets harder to change the longer it stays.
3. **Conflict** with something already decided or with a rule of the project.
4. **Operation**: a user loses data that cannot be recovered.
5. **Security**: it may leave a vulnerability.
6. **Wrong result nobody notices**: the app runs and reports no error, but a user gets wrong figures or information.
7. **Outage**: the app or a main function cannot be used, or becomes too slow to use as the data grows.
8. **Records that cannot be trusted**: a history or log misses entries or names the wrong person.
9. **Outside dependency**: a library, service, or supplier is added or changed; it creates a cost; it is hard to replace later.
10. **Law and personal data**: collecting, keeping, sharing, or deleting information about users.
11. **Weaker checks**: a test, a rule, or a blocking step is removed or loosened.
12. **Sensitive areas** that the project names in its `AGENTS.md`.

An issue is `small` when it belongs to none of these groups and there is a stated basis for that. When it is not clear, it is `large`.
