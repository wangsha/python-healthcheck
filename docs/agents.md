# Coding agents

Use the **python-healthcheck** skill when adding or reviewing service health
checks. It includes five runnable Python examples and guidance on driver
timeouts, response contracts and Kubernetes behavior.

## Install in the target project

Review the [skill source](https://github.com/wangsha/python-healthcheck/tree/main/skills/python-healthcheck)
and run the following from the service repository with Node.js and npm installed.

```sh
npx skills add wangsha/python-healthcheck --skill python-healthcheck
```

Choose your agent and project scope when prompted. The skill provides
instructions. Add the Python package separately with the project's package
manager. See [framework installation](examples.md).

## Example task

> Use the python-healthcheck skill in this FastAPI orders service. PostgreSQL
> is required to accept orders. Redis only speeds up reads. Preserve existing
> URLs, expose internal liveness and readiness, and test database failure and
> recovery without a live database. Report the expected probe codes.

Review the result against [the production checklist](best-practices.md).
In this example a Redis outage should leave the service ready. A PostgreSQL
outage should make readiness fail while the process stays live.

## Reference material

- [Machine-readable documentation index](https://wangsha-python-healthcheck.docs7.io/llms.txt)
- [Public API and defaults](api.md)
- [Contributor instructions](https://github.com/wangsha/python-healthcheck/blob/main/AGENTS.md)
  for changes to the library itself
