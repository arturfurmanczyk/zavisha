# Profile: Magento 2

What to check in a Magento 2 codebase, and what each finding tells you. Read the files named by the inventory;
never open a file listed under `excluded`.

- **Modules.** Each module has `etc/module.xml` (name and `sequence`, which is the declared load order and a
  dependency). A module under `app/code/` is custom code, one under `vendor/` is a package (the inventory skips
  `vendor/`, so mention that custom code is the only part checked). Compare `sequence` with `composer.json`
  requirements to see hidden dependencies.
- **Dependency injection.** In `etc/di.xml` (and the area files `etc/frontend/di.xml`, `etc/adminhtml/di.xml`,
  `etc/webapi_rest/di.xml`) look at `<preference>` (a class replaced by another: a core override), `<plugin>`
  (interceptors around a public method: they change behaviour of code you do not own) and `<virtualType>`.
  Many preferences on core classes are a risk and a tech-debt candidate.
- **Observers and events.** `etc/events.xml` lists observers on events. Note which events they listen to and
  whether the observer does heavy work or calls an external system.
- **Cron.** `etc/crontab.xml` lists scheduled jobs with their schedule and class. A job that talks to another
  system is an integration; a job that rewrites data is a data-store writer.
- **Queues.** `etc/queue_consumer.xml`, `queue_topology.xml`, `queue_publisher.xml` and `communication.xml`
  describe message topics, consumers and the connection (for example a message broker). Each topic with a
  consumer is an integration or an asynchronous flow.
- **Database schema.** `etc/db_schema.xml` declares tables, columns, indexes and foreign keys; compare it with
  `etc/db_schema_whitelist.json` and with `Setup/Patch/` data and schema patches. A table owned by a custom
  module is a data store.
- **Web API.** `etc/webapi.xml` lists REST routes, the service class behind each and the ACL resource. Routes
  are the module's exposed interfaces.
- **Core overrides.** Files that copy or shadow core templates, layout or classes (a `preference` on a core
  class, a theme override, a patch in `patches/` or a `composer.json` patch list). These make upgrades costly.
- **`app/etc/env.php`.** This file holds credentials and is excluded. Name it as present in the inventory
  `excluded` list and never open it, quote it or infer values from it. Where the configuration of connections
  (database, cache, queue broker, session) is needed, write "no data" and an open question for the owner.
- **Also mention.** The Magento version from `composer.json` (only if it is stated there), the PHP constraint,
  and third-party extensions found as `require` entries, each with the line that shows it.
