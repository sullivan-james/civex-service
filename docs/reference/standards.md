# Open standards

<!-- Generated from src/civex/domain/crosswalk/registry.yaml by
     docs/_gen/standards.py: edit the registry, not this page. -->

What each open standard does with each part of a civex project. *Supported* standards are ones civex reads or writes.

| Standard | Version | Supported |
|---|---|---|
| [Frictionless Data Package and Table Schema](https://datapackage.org/) | 2.0 | yes |
| [JSON Schema](https://json-schema.org/draft/2020-12) | 2020-12 | not yet |
| [RO-Crate](https://www.researchobject.org/ro-crate/) | 1.2 | not yet |
| [DataCite Metadata Schema](https://datacite-metadata-schema.readthedocs.io/en/4.6/) | 4.6 | yes |
| [BagIt (RFC 8493)](https://www.rfc-editor.org/rfc/rfc8493) | 1.0 | yes |
| [Darwin Core](https://dwc.tdwg.org/) |  | not yet |

| Grade | Means |
|---|---|
| exact | the standard holds it as civex does |
| extension | the standard has no place for it; civex adds a property of its own (`ext`) |
| lossy | the standard holds part of it; what is lost is said |
| none | the standard can't hold it; the reason is said |

*Checked* links the standard's own text the entry was checked against; an entry not yet checked is a first reading.

## Frictionless Data Package and Table Schema

| civex | Grade | Term | Lost, or why | Checked |
|---|---|---|---|---|
| `field.string` | exact | `type: string` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.longtext` | lossy | `type: string` | that the text runs over several lines | [yes](https://datapackage.org/standard/table-schema/) |
| `field.integer` | exact | `type: integer` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.float` | exact | `type: number` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.boolean` | exact | `type: boolean` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.date` | lossy | `type: date / yearmonth / year, else string with a pattern` | no one type holds 2019, 2019-06 and 2019-06-14 in one column; a field taking more than one precision is a string with a pattern | [yes](https://datapackage.org/standard/table-schema/) |
| `field.datetime` | exact | `type: datetime` | written in UTC with Z | [yes](https://datapackage.org/standard/table-schema/) |
| `field.geo` | exact | `type: geojson` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file` | lossy | `type: string (the file's path); the file itself a Data Resource` `civex:file` | the column holds a path, not the file; the file's own entry carries its hash and size | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file_list` | lossy | `type: array (a JSON array of paths)` `civex:file` | the column holds paths, not files | [yes](https://datapackage.org/standard/table-schema/) |
| `field.reference` | exact | `foreignKeys to the target table's id` | needs the target kind exported as a table with an id column | [yes](https://datapackage.org/standard/table-schema/) |
| `field.reference_list` | lossy | `type: array (a JSON array of ids)` | the key check: civex writes no foreign key from a list column | [yes](https://datapackage.org/standard/table-schema/) |
| `field.url` | exact | `type: string, format: uri` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.tags` | exact | `type: array (a JSON array of strings)` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.formula` | lossy | `a column of the result's type` `civex:computed` | that the value is worked out | [yes](https://datapackage.org/standard/table-schema/) |
| `field.string.restriction.choices` | exact | `constraints.enum` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.string.restriction.max_length` | exact | `constraints.maxLength` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.longtext.restriction.max_length` | exact | `constraints.maxLength` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.string.restriction.from_filename` | extension | `civex:fromFilename` | how a value is filled from a file's name | [yes](https://datapackage.org/standard/table-schema/) |
| `field.integer.restriction.from_filename` | extension | `civex:fromFilename` | how a value is filled from a file's name | [yes](https://datapackage.org/standard/table-schema/) |
| `field.float.restriction.from_filename` | extension | `civex:fromFilename` | how a value is filled from a file's name | [yes](https://datapackage.org/standard/table-schema/) |
| `field.date.restriction.from_filename` | extension | `civex:fromFilename` | how a value is filled from a file's name | [yes](https://datapackage.org/standard/table-schema/) |
| `field.datetime.restriction.from_filename` | extension | `civex:fromFilename` | how a value is filled from a file's name | [yes](https://datapackage.org/standard/table-schema/) |
| `field.integer.restriction.min` | exact | `constraints.minimum` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.integer.restriction.max` | exact | `constraints.maximum` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.float.restriction.min` | exact | `constraints.minimum` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.float.restriction.max` | exact | `constraints.maximum` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.float.restriction.unit` | extension | `civex:unit` | Table Schema has no unit property | [yes](https://datapackage.org/standard/table-schema/) |
| `field.formula.restriction.unit` | extension | `civex:unit` | Table Schema has no unit property | [yes](https://datapackage.org/standard/table-schema/) |
| `field.date.restriction.min` | lossy | `constraints.minimum` | civex compares whole periods (2020 against 2020-03); the standard compares values | [yes](https://datapackage.org/standard/table-schema/) |
| `field.date.restriction.max` | lossy | `constraints.maximum` | civex compares whole periods (2020 against 2020-03); the standard compares values | [yes](https://datapackage.org/standard/table-schema/) |
| `field.datetime.restriction.min` | exact | `constraints.minimum` | an instant compares exactly, unlike a partial date | [yes](https://datapackage.org/standard/table-schema/) |
| `field.datetime.restriction.max` | exact | `constraints.maximum` | an instant compares exactly, unlike a partial date | [yes](https://datapackage.org/standard/table-schema/) |
| `field.date.restriction.precision` | extension | `civex:precision` | a field fixed to one precision is type year, yearmonth or date exactly | [yes](https://datapackage.org/standard/table-schema/) |
| `field.datetime.restriction.timezone` | extension | `civex:timezone` | the zone naive input is read in; values are UTC | [yes](https://datapackage.org/standard/table-schema/) |
| `field.geo.restriction.geometry_types` | extension | `civex:geometryTypes` | constraints.jsonSchema is for array and object columns only | [yes](https://datapackage.org/standard/table-schema/) |
| `field.geo.restriction.bbox` | extension | `civex:bbox` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file.restriction.accept` | extension | `civex:accept` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file.restriction.max_size` | extension | `civex:maxSize` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file.restriction.filename_template` | extension | `civex:filenameTemplate` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file.restriction.upload_to_host` | extension | `civex:uploadToHost` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file_list.restriction.accept` | extension | `civex:accept` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file_list.restriction.max_size` | extension | `civex:maxSize` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file_list.restriction.filename_template` | extension | `civex:filenameTemplate` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.file_list.restriction.upload_to_host` | extension | `civex:uploadToHost` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.reference.restriction.schema` | exact | `foreignKeys reference.resource` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.reference_list.restriction.schema` | extension | `civex:targetSchema` | civex writes no foreign key from a list column: a foreign key's fields hold one value each | [yes](https://datapackage.org/standard/table-schema/) |
| `field.formula.restriction.expression` | extension | `civex:expression` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.formula.restriction.result` | exact | `the column's type` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.formula.restriction.decimals` | extension | `civex:decimals` | how the value is rounded when shown | [yes](https://datapackage.org/standard/glossary/) |
| `field.id` | extension | `civex:id` | a field descriptor may carry extra properties | [yes](https://datapackage.org/standard/glossary/) |
| `field.name` | exact | `name` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.label` | exact | `title` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.required` | exact | `constraints.required` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.default_value` | extension | `civex:default` | Table Schema has no default | [yes](https://datapackage.org/standard/table-schema/) |
| `field.position` | exact | `the order of fields` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.description` | exact | `description` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.term` | extension | `civex:term` | rdfType names a class, not a property | [yes](https://datapackage.org/standard/table-schema/) |
| `field.float.restriction.unit_code` | extension | `civex:unitCode` | Table Schema has no unit property | [yes](https://datapackage.org/standard/table-schema/) |
| `field.formula.restriction.unit_code` | extension | `civex:unitCode` | Table Schema has no unit property | [yes](https://datapackage.org/standard/table-schema/) |
| `schema` | exact | `a Data Resource with type: table and a schema` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `schema.id` | extension | `civex:id` |  | [yes](https://datapackage.org/standard/glossary/) |
| `schema.name` | lossy | `name (of the resource)` | capitals and any character but a-z, 0-9, ., - and _ (the name as civex has it is civex:name) | [yes](https://datapackage.org/standard/data-resource/) |
| `schema.label` | exact | `title` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `schema.description` | exact | `description` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `schema.term` | extension | `civex:term` | rdfType is on fields, not resources | [yes](https://datapackage.org/standard/table-schema/) |
| `schema.parent_id` | exact | `foreignKeys on parent_record_id to the parent kind's table` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `schema.display_template` | extension | `civex:displayTemplate` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `schema.unique_keys` | exact | `uniqueKeys` | the key must include parent_record_id (or the collection for top-level records), as civex scopes it; without it the key is stricter than civex | [yes](https://datapackage.org/standard/table-schema/) |
| `schema.charts` | none |  | charts are civex's own | [yes](https://datapackage.org/standard/data-package/) |
| `collection` | extension | `civex:collections` | a package has no level above its tables: the collections are listed on the package | [yes](https://datapackage.org/standard/glossary/) |
| `collection.id` | extension | `civex:collections (id)` |  | [yes](https://datapackage.org/standard/glossary/) |
| `collection.name` | extension | `civex:collections (name)` |  | [yes](https://datapackage.org/standard/glossary/) |
| `collection.description` | extension | `civex:collections (description)` |  | [yes](https://datapackage.org/standard/glossary/) |
| `collection.timezone` | extension | `civex:collections (timezone)` |  | [yes](https://datapackage.org/standard/glossary/) |
| `collection.scope` | extension | `civex:collections (scope)` |  | [yes](https://datapackage.org/standard/glossary/) |
| `record` | exact | `a row` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `record.id` | exact | `an id column, type: string, format: uuid` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `record.iri` | lossy | `the id column (format: uuid)` | the IRI's form: a reader makes urn:uuid:<id> itself | [yes](https://datapackage.org/standard/table-schema/) |
| `record.dataset_id` | none |  | a kind's table holds its records of every collection, with no collection column | [yes](https://datapackage.org/standard/data-resource/) |
| `record.schema_id` | exact | `which resource (table) the row is in` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `record.parent_record_id` | exact | `a parent_record_id column with foreignKeys` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `record.created_at` | none |  | a release's tables leave out when each record was made and changed: history, which the Civex copy keeps | [yes](https://datapackage.org/standard/table-schema/) |
| `record.updated_at` | none |  | a release's tables leave out when each record was made and changed: history, which the Civex copy keeps | [yes](https://datapackage.org/standard/table-schema/) |
| `record.missing_value` | exact | `missingValues` | civex writes a blank | [yes](https://datapackage.org/standard/table-schema/) |
| `file` | exact | `a Data Resource with path` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `file.sha256` | exact | `hash (sha256:...)` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `file.filename` | lossy | `path` | the name alone: it becomes part of the path | [yes](https://datapackage.org/standard/data-resource/) |
| `file.size` | exact | `bytes` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `file.media_type` | exact | `mediatype` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `project` | exact | `a Data Package` |  | [yes](https://datapackage.org/standard/data-package/) |
| `project.id` | exact | `id` | a globally unique identifier such as a UUID | [yes](https://datapackage.org/standard/data-package/) |
| `bundle` | lossy | `a zipped Data Package` | notes, views, charts, workflows and history: a bundle is civex's lossless form | [yes](https://datapackage.org/standard/data-package/) |
| `history` | none |  | a package is one state, with no history | [yes](https://datapackage.org/standard/data-package/) |
| `workflow` | none |  | workflows are civex's own | [yes](https://datapackage.org/standard/data-package/) |
| `workflow.port` | extension | `civex:ports` | every port, its kind and its sha256, listed on the package; each resource names its port in civex:port | [yes](https://datapackage.org/standard/glossary/) |
| `workflow.port.table` | exact | `a Data Resource with type: table and a Table Schema, made from <name>.types.csv` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `workflow.port.files` | extension | `civex:port` | a folder: one resource per file, each naming the port in civex:port | [yes](https://datapackage.org/standard/glossary/) |
| `workflow.port.value` | extension | `civex:port` | a text/plain resource holding one value | [yes](https://datapackage.org/standard/glossary/) |
| `note` | none |  | notes on records are civex's own | [yes](https://datapackage.org/standard/data-package/) |
| `release` | exact | `a Data Package` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.citation_file` | none |  | CITATION.cff and the citation text are worked out from the release; they travel beside the package | [yes](https://datapackage.org/standard/data-package/) |
| `release.name` | exact | `version` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.title` | exact | `title` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.description` | exact | `description` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.doi` | exact | `id` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.created_at` | exact | `created` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.published_at` | none |  | a package says when it was made (release.created_at), not when it was published | [yes](https://datapackage.org/standard/data-package/) |
| `release.content_hash` | extension | `civex:contentHash` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.bundle_sha256` | none |  | the package lists the tables and files; the records in Civex's own format are a view of their own beside it | [yes](https://datapackage.org/standard/data-package/) |
| `release.bundle_size` | none |  | the package lists the tables and files; the records in Civex's own format are a view of their own beside it | [yes](https://datapackage.org/standard/data-package/) |
| `release.scope` | extension | `civex:scope` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.counts` | extension | `civex:counts` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.civex_version` | none |  | a package names no software; release.json beside it does | [yes](https://datapackage.org/standard/data-package/) |
| `release.withdrawn_at` | none |  | a package does not say it was withdrawn | [yes](https://datapackage.org/standard/data-package/) |
| `release.yanked_at` | none |  | a package does not say it was yanked | [yes](https://datapackage.org/standard/data-package/) |
| `citation.creators` | lossy | `contributors (title, givenName, familyName, path, organization, roles: creator)` | ROR ids, every affiliation but the first, and the ORCID as an id (its URL is the path) | [yes](https://datapackage.org/standard/data-package/) |
| `citation.contributors` | lossy | `contributors (roles)` | ROR ids, every affiliation but the first, the ORCID as an id (its URL is the path); roles are free words | [yes](https://datapackage.org/standard/data-package/) |
| `citation.licence` | lossy | `licenses (name, path, title)` | that the id is SPDX's: a package's licence name is an Open Definition id, the same for the common open licences but not for every one | [yes](https://datapackage.org/standard/data-package/) |
| `citation.keywords` | exact | `keywords` |  | [yes](https://datapackage.org/standard/data-package/) |
| `citation.language` | none |  | a package has no language of its own | [yes](https://datapackage.org/standard/data-package/) |
| `citation.funding` | none |  | a package names no funders | [yes](https://datapackage.org/standard/data-package/) |
| `citation.related_identifiers` | none |  | a package lists the sources it was made from, without kinds of relation | [yes](https://datapackage.org/standard/data-package/) |
| `citation.publisher` | lossy | `contributors (roles: publisher)` | kept as one more contributor | [yes](https://datapackage.org/standard/data-package/) |
| `citation.resource_type` | none |  | a Data Package is always data | [yes](https://datapackage.org/standard/data-package/) |
| `creator.type` | lossy | `givenName / familyName` | whether it is a person or an organisation, said only by names given apart | [yes](https://datapackage.org/standard/data-package/) |
| `creator.given` | exact | `givenName` |  | [yes](https://datapackage.org/standard/data-package/) |
| `creator.family` | exact | `familyName` |  | [yes](https://datapackage.org/standard/data-package/) |
| `creator.name` | exact | `title` |  | [yes](https://datapackage.org/standard/data-package/) |
| `creator.orcid` | lossy | `path` | the ORCID as an id: its URL is the contributor's path | [yes](https://datapackage.org/standard/data-package/) |
| `creator.affiliations` | lossy | `organization` | ROR ids and every affiliation but the first | [yes](https://datapackage.org/standard/data-package/) |
| `creator.role` | exact | `roles` |  | [yes](https://datapackage.org/standard/data-package/) |

## JSON Schema

- Unless listed below, `collection`, `collection.*`, `release`, `release.*`, `citation.*`, `creator.*`, `project`, `bundle`, `history`, `workflow`, `workflow.*`, `note`: **none**. JSON Schema describes the shape of values, not a set of records or a published work
- Unless listed below, `file`, `file.*`: **none**. A schema holds no inventory of files; a file field's value is under field.file

| civex | Grade | Term | Lost, or why | Checked |
|---|---|---|---|---|
| `field.string` | exact | `type: string` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.longtext` | lossy | `type: string` | that the text runs over several lines | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.integer` | exact | `type: integer` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.float` | exact | `type: number` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.boolean` | exact | `type: boolean` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.date` | lossy | `format: date, else string with a pattern` | no format for a partial date; a field taking year or month is a string with a pattern | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.datetime` | exact | `format: date-time` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.geo` | extension | `civex:geojson` | type: object; no GeoJSON primitive | not yet |
| `field.file` | lossy | `type: string (path)` | the file itself | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.file_list` | lossy | `type: array of strings (paths)` | the files themselves | not yet |
| `field.reference` | lossy | `type: string, format: uuid` | that the id must be a record of the target kind | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.reference_list` | lossy | `type: array, format: uuid items` | that each id must be a record of the target kind | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.url` | exact | `format: uri` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.tags` | exact | `type: array of strings` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.formula` | lossy | `readOnly: true` | how the value is worked out | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.string.restriction.choices` | exact | `enum` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.string.restriction.max_length` | exact | `maxLength` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.longtext.restriction.max_length` | exact | `maxLength` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.string.restriction.from_filename` | extension | `civex:fromFilename` | an annotation keyword | not yet |
| `field.integer.restriction.from_filename` | extension | `civex:fromFilename` | an annotation keyword | not yet |
| `field.float.restriction.from_filename` | extension | `civex:fromFilename` | an annotation keyword | not yet |
| `field.date.restriction.from_filename` | extension | `civex:fromFilename` | an annotation keyword | not yet |
| `field.datetime.restriction.from_filename` | extension | `civex:fromFilename` | an annotation keyword | not yet |
| `field.integer.restriction.min` | exact | `minimum` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.integer.restriction.max` | exact | `maximum` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.float.restriction.min` | exact | `minimum` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.float.restriction.max` | exact | `maximum` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.float.restriction.unit` | extension | `civex:unit` | no unit keyword | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.formula.restriction.unit` | extension | `civex:unit` | no unit keyword | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.date.restriction.min` | extension | `civex:min` | no keyword bounds a date | not yet |
| `field.date.restriction.max` | extension | `civex:max` | no keyword bounds a date | not yet |
| `field.datetime.restriction.min` | extension | `civex:min` | no keyword bounds a date-time | not yet |
| `field.datetime.restriction.max` | extension | `civex:max` | no keyword bounds a date-time | not yet |
| `field.date.restriction.precision` | extension | `civex:precision` | the pattern says what is accepted; the precision names it | not yet |
| `field.datetime.restriction.timezone` | extension | `civex:timezone` |  | not yet |
| `field.geo.restriction.geometry_types` | exact | `enum on the geometry's type` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.geo.restriction.bbox` | extension | `civex:bbox` | no keyword tests a box, least of all one across the antimeridian | not yet |
| `field.file.restriction.accept` | extension | `civex:accept` |  | not yet |
| `field.file.restriction.max_size` | extension | `civex:maxSize` |  | not yet |
| `field.file.restriction.filename_template` | extension | `civex:filenameTemplate` |  | not yet |
| `field.file.restriction.upload_to_host` | extension | `civex:uploadToHost` |  | not yet |
| `field.file_list.restriction.accept` | extension | `civex:accept` |  | not yet |
| `field.file_list.restriction.max_size` | extension | `civex:maxSize` |  | not yet |
| `field.file_list.restriction.filename_template` | extension | `civex:filenameTemplate` |  | not yet |
| `field.file_list.restriction.upload_to_host` | extension | `civex:uploadToHost` |  | not yet |
| `field.reference.restriction.schema` | none |  | no keyword links one document's values to another's | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.reference_list.restriction.schema` | none |  | no keyword links one document's values to another's | not yet |
| `field.formula.restriction.expression` | extension | `civex:expression` |  | not yet |
| `field.formula.restriction.result` | exact | `type` |  | not yet |
| `field.formula.restriction.decimals` | extension | `civex:decimals` |  | not yet |
| `field.id` | extension | `civex:id` |  | not yet |
| `field.name` | exact | `the property's key` |  | not yet |
| `field.label` | exact | `title` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.required` | exact | `required` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.default_value` | exact | `default` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.position` | lossy | `properties` | the order: an object's keys have none | not yet |
| `field.description` | exact | `description` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.term` | extension | `civex:term` |  | not yet |
| `field.float.restriction.unit_code` | extension | `civex:unitCode` |  | not yet |
| `field.formula.restriction.unit_code` | extension | `civex:unitCode` |  | not yet |
| `schema` | exact | `a $defs entry` |  | not yet |
| `schema.id` | extension | `civex:id` |  | not yet |
| `schema.name` | exact | `the $defs key` |  | not yet |
| `schema.label` | exact | `title` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `schema.description` | exact | `description` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `schema.term` | extension | `civex:term` |  | not yet |
| `schema.parent_id` | lossy | `$defs` | which kind goes inside which | not yet |
| `schema.display_template` | extension | `civex:displayTemplate` |  | not yet |
| `schema.unique_keys` | lossy | `uniqueItems` | uniqueness over chosen fields | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `schema.charts` | none |  | charts are civex's own | not yet |
| `record` | exact | `an instance` |  | not yet |
| `record.id` | exact | `format: uuid` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `record.iri` | exact | `format: iri` |  | not yet |
| `record.dataset_id` | none |  | a schema says nothing of which set a value belongs to | not yet |
| `record.schema_id` | exact | `which $defs entry it fits` |  | not yet |
| `record.parent_record_id` | lossy | `type: string, format: uuid` | that the id must be the parent's | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `record.created_at` | exact | `format: date-time` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `record.updated_at` | exact | `format: date-time` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `record.missing_value` | lossy | `null, or the key left out` | the two are one in civex | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `project.id` | exact | `$id` |  | not yet |

## RO-Crate

- Unless listed below, `workflow.*`: **extension**. a port is a FormalParameter; a later sub-phase writes the run crate
- Unless listed below, `creator.*`: **exact**.

| civex | Grade | Term | Lost, or why | Checked |
|---|---|---|---|---|
| `field.string` | extension | `PropertyValue` | RO-Crate has no model of columns; schema.org PropertyValue describes one | not yet |
| `field.longtext` | extension | `PropertyValue` | as field.string | not yet |
| `field.integer` | extension | `valueType Integer` |  | not yet |
| `field.float` | extension | `valueType Number` |  | not yet |
| `field.boolean` | extension | `valueType Boolean` |  | not yet |
| `field.date` | extension | `valueType Date` | schema.org Date takes year and year-month forms | not yet |
| `field.datetime` | extension | `valueType DateTime` |  | not yet |
| `field.geo` | extension | `GeoShape` |  | not yet |
| `field.file` | exact | `File data entity` |  | not yet |
| `field.file_list` | exact | `hasPart, one File each` |  | not yet |
| `field.reference` | exact | `@id link between entities` | needs an IRI for records (record.iri) | not yet |
| `field.reference_list` | exact | `repeated @id links` |  | not yet |
| `field.url` | extension | `valueType URL` |  | not yet |
| `field.tags` | extension | `additionalProperty` | keywords belong to a whole dataset, not a record | not yet |
| `field.formula` | none |  | no place for a worked-out value's expression | not yet |
| `field.string.restriction.choices` | extension | `civex:choices` |  | not yet |
| `field.string.restriction.max_length` | none |  | RO-Crate describes no rules on values | not yet |
| `field.longtext.restriction.max_length` | none |  | RO-Crate describes no rules on values | not yet |
| `field.string.restriction.from_filename` | none |  | how values are filled is civex's own | not yet |
| `field.integer.restriction.from_filename` | none |  | how values are filled is civex's own | not yet |
| `field.float.restriction.from_filename` | none |  | how values are filled is civex's own | not yet |
| `field.date.restriction.from_filename` | none |  | how values are filled is civex's own | not yet |
| `field.datetime.restriction.from_filename` | none |  | how values are filled is civex's own | not yet |
| `field.integer.restriction.min` | extension | `minValue` |  | not yet |
| `field.integer.restriction.max` | extension | `maxValue` |  | not yet |
| `field.float.restriction.min` | extension | `minValue` |  | not yet |
| `field.float.restriction.max` | extension | `maxValue` |  | not yet |
| `field.float.restriction.unit` | extension | `unitText` | schema.org PropertyValue | not yet |
| `field.formula.restriction.unit` | extension | `unitText` | schema.org PropertyValue | not yet |
| `field.date.restriction.min` | none |  | RO-Crate describes no rules on values | not yet |
| `field.date.restriction.max` | none |  | RO-Crate describes no rules on values | not yet |
| `field.datetime.restriction.min` | none |  | RO-Crate describes no rules on values | not yet |
| `field.datetime.restriction.max` | none |  | RO-Crate describes no rules on values | not yet |
| `field.date.restriction.precision` | none |  | RO-Crate describes no rules on values | not yet |
| `field.datetime.restriction.timezone` | none |  | how input is read is civex's own | not yet |
| `field.geo.restriction.geometry_types` | none |  | RO-Crate describes no rules on values | not yet |
| `field.geo.restriction.bbox` | none |  | RO-Crate describes no rules on values | not yet |
| `field.file.restriction.accept` | none |  | RO-Crate describes no rules on values | not yet |
| `field.file.restriction.max_size` | none |  | RO-Crate describes no rules on values | not yet |
| `field.file.restriction.filename_template` | none |  | how files are named is civex's own | not yet |
| `field.file.restriction.upload_to_host` | none |  | where files are kept is civex's own | not yet |
| `field.file_list.restriction.accept` | none |  | RO-Crate describes no rules on values | not yet |
| `field.file_list.restriction.max_size` | none |  | RO-Crate describes no rules on values | not yet |
| `field.file_list.restriction.filename_template` | none |  | how files are named is civex's own | not yet |
| `field.file_list.restriction.upload_to_host` | none |  | where files are kept is civex's own | not yet |
| `field.reference.restriction.schema` | extension | `civex:targetSchema` |  | not yet |
| `field.reference_list.restriction.schema` | extension | `civex:targetSchema` |  | not yet |
| `field.formula.restriction.expression` | none |  | no place for a worked-out value's expression | not yet |
| `field.formula.restriction.result` | none |  | no place for a worked-out value's expression | not yet |
| `field.formula.restriction.decimals` | none |  | how a value is shown is civex's own | not yet |
| `field.id` | extension | `identifier` |  | not yet |
| `field.name` | extension | `propertyID` |  | not yet |
| `field.label` | extension | `name` |  | not yet |
| `field.required` | none |  | RO-Crate describes no rules on values | not yet |
| `field.default_value` | none |  | how new records are filled is civex's own | not yet |
| `field.position` | none |  | RO-Crate has no model of columns | not yet |
| `field.description` | extension | `description` | on the column's PropertyValue | not yet |
| `field.term` | exact | `propertyID` |  | not yet |
| `field.float.restriction.unit_code` | extension | `unitCode` | schema.org PropertyValue | not yet |
| `field.formula.restriction.unit_code` | extension | `unitCode` | schema.org PropertyValue | not yet |
| `schema` | extension | `civex:kind` | RO-Crate has no model of tables | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `schema.id` | extension | `identifier` |  | not yet |
| `schema.name` | extension | `civex:kind` |  | not yet |
| `schema.label` | exact | `name` |  | not yet |
| `schema.description` | exact | `description` |  | not yet |
| `schema.term` | extension | `additionalType` |  | not yet |
| `schema.parent_id` | exact | `hasPart / isPartOf` |  | not yet |
| `schema.display_template` | none |  | how records are named on screen is civex's own | not yet |
| `schema.unique_keys` | none |  | RO-Crate describes no rules on values | not yet |
| `schema.charts` | none |  | charts are civex's own | not yet |
| `collection` | exact | `Dataset with hasPart` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `collection.id` | exact | `identifier` |  | not yet |
| `collection.name` | exact | `name` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `collection.description` | exact | `description` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `collection.timezone` | extension | `civex:timezone` |  | not yet |
| `collection.scope` | extension | `civex:scope` |  | not yet |
| `record` | extension | `Thing` | a contextual entity per record | not yet |
| `record.id` | exact | `@id (urn:uuid:...)` |  | not yet |
| `record.iri` | exact | `@id` |  | not yet |
| `record.dataset_id` | exact | `hasPart (from the collection's Dataset)` |  | not yet |
| `record.schema_id` | extension | `civex:kind` |  | not yet |
| `record.parent_record_id` | exact | `isPartOf` |  | not yet |
| `record.created_at` | exact | `dateCreated` |  | not yet |
| `record.updated_at` | exact | `dateModified` |  | not yet |
| `record.missing_value` | none |  | a missing value is just absent | not yet |
| `file` | exact | `File data entity` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `file.sha256` | extension | `sha256` |  | not yet |
| `file.filename` | exact | `name` |  | not yet |
| `file.size` | exact | `contentSize` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `file.media_type` | exact | `encodingFormat` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `project` | exact | `the Root Data Entity` |  | not yet |
| `project.id` | exact | `identifier` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `bundle` | lossy | `a zipped crate` | notes, views, charts and history: a bundle is civex's lossless form | not yet |
| `history` | lossy | `CreateAction / UpdateAction` | history is pruned after a time, so it is not exported as provenance | not yet |
| `workflow` | extension | `Workflow RO-Crate profile` | a later sub-phase writes the workflow manifest | not yet |
| `note` | extension | `comment` |  | not yet |
| `release` | exact | `the Root Data Entity` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.citation_file` | none |  | CITATION.cff travels beside the crate as a file | not yet |
| `release.name` | exact | `version` |  | not yet |
| `release.title` | exact | `name` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.description` | exact | `description` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.doi` | exact | `identifier` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.created_at` | exact | `datePublished` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.published_at` | lossy | `datePublished` | kept apart from when it was made | not yet |
| `release.content_hash` | extension | `civex:contentHash` | no standard term for a hash of the content as a whole | not yet |
| `release.bundle_sha256` | extension | `sha256` |  | not yet |
| `release.bundle_size` | exact | `contentSize` |  | not yet |
| `release.scope` | extension | `civex:scope` |  | not yet |
| `release.counts` | extension | `civex:counts` |  | not yet |
| `release.civex_version` | extension | `civex:version` |  | not yet |
| `release.withdrawn_at` | none |  | a crate does not say it was withdrawn | not yet |
| `release.yanked_at` | none |  | a crate does not say it was yanked | not yet |
| `citation.creators` | exact | `author` |  | not yet |
| `citation.contributors` | lossy | `contributor` | what each did (the role) | not yet |
| `citation.licence` | exact | `license (a CreativeWork with its URL as @id)` |  | not yet |
| `citation.keywords` | exact | `keywords` |  | not yet |
| `citation.language` | exact | `inLanguage` |  | not yet |
| `citation.funding` | exact | `funder and funding (Grant)` |  | not yet |
| `citation.related_identifiers` | lossy | `citation, isBasedOn, isPartOf` | relation types schema.org has no property for | not yet |
| `citation.publisher` | exact | `publisher` |  | not yet |
| `citation.resource_type` | exact | `@type Dataset` |  | not yet |
| `creator.role` | lossy | `Role` | DataCite's role names | not yet |

## DataCite Metadata Schema

- Unless listed below, `field.*`, `schema`, `schema.*`, `record`, `record.*`, `collection`, `collection.*`, `note`, `history`, `workflow`, `workflow.*`: **none**. DataCite describes a whole work; none of its properties models tables, fields or records (the release's data dictionary is written as text, a Description of type TechnicalInfo)
- Unless listed below, `file`, `file.*`: **none**. DataCite has Size and Format for the whole work only, nothing per file

| civex | Grade | Term | Lost, or why | Checked |
|---|---|---|---|---|
| `field.geo` | none |  | GeoLocation is a place, point, box or polygon for the whole work; civex does not work one out from the records' values | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/geolocation/) |
| `project` | lossy | `RelatedIdentifier (URN, relationType IsVersionOf)` | everything but its id: a DataCite record describes a release, which says it is a version of the project | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/relatedidentifier/) |
| `project.id` | lossy | `RelatedIdentifier (urn:uuid:<id>, URN, IsVersionOf)` | it is the project's id, not the record's: written as a work the release is a version of | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/relatedidentifier/) |
| `bundle` | none |  | a bundle is a file of the work, not metadata: no DataCite property holds one | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/overview/) |
| `release` | exact | `the resource (ResourceType, resourceTypeGeneral from citation.resource_type)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/resourcetype/) |
| `release.citation_file` | none |  | no DataCite property holds a citation text: datacite.json travels beside CITATION.cff | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/overview/) |
| `release.name` | exact | `Version` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/version/) |
| `release.title` | exact | `Title` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/title/) |
| `release.description` | exact | `Description (descriptionType Abstract)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/description/) |
| `release.doi` | exact | `Identifier (identifierType DOI)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/overview/) |
| `release.created_at` | lossy | `Date (dateType Created)` | the time of day: civex writes the date | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/date/) |
| `release.published_at` | lossy | `PublicationYear and Date (dateType Issued)` | the time of day | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/date/) |
| `release.content_hash` | lossy | `AlternateIdentifier (alternateIdentifierType: civex content hash)` | how the hash is worked out: the type is free text | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/alternateidentifier/) |
| `release.bundle_sha256` | none |  | no DataCite property holds a checksum | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/overview/) |
| `release.bundle_size` | lossy | `Size` | it is free text | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/size/) |
| `release.scope` | none |  | which collections went in is civex's own: no DataCite property holds it | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/overview/) |
| `release.counts` | lossy | `Size` | it is free text | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/size/) |
| `release.civex_version` | none |  | no DataCite property holds the software that made the work | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/overview/) |
| `release.withdrawn_at` | lossy | `Date (dateType Withdrawn)` | why it was withdrawn, and the time of day | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/date/) |
| `release.yanked_at` | lossy | `Date (dateType Withdrawn)` | that its data was given up, and why: it reads as a withdrawal | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/date/) |
| `citation.creators` | exact | `Creator` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/creator/) |
| `citation.contributors` | exact | `Contributor (contributorType; one entry per role)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/contributor/) |
| `citation.licence` | exact | `Rights (rightsURI, rightsIdentifier, rightsIdentifierScheme SPDX)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/rights/) |
| `citation.keywords` | exact | `Subject` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/subject/) |
| `citation.language` | exact | `Language` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/language/) |
| `citation.funding` | exact | `FundingReference (funderName, funderIdentifier, awardNumber, awardURI, awardTitle)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/fundingreference/) |
| `citation.related_identifiers` | exact | `RelatedIdentifier (relatedIdentifierType, relationType)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/relatedidentifier/) |
| `citation.publisher` | exact | `Publisher (name)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/publisher/) |
| `citation.resource_type` | exact | `ResourceType (resourceTypeGeneral)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/resourcetype/) |
| `creator.type` | exact | `nameType (Personal, Organizational)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/creator/) |
| `creator.given` | exact | `givenName` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/creator/) |
| `creator.family` | exact | `familyName (and creatorName as Family, Given)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/creator/) |
| `creator.name` | exact | `creatorName (nameType Organizational)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/creator/) |
| `creator.orcid` | exact | `nameIdentifier (nameIdentifierScheme ORCID, schemeURI https://orcid.org/)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/creator/) |
| `creator.affiliations` | exact | `affiliation (affiliationIdentifier, affiliationIdentifierScheme ROR)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/creator/) |
| `creator.role` | exact | `contributorType (a contributor's one type)` |  | [yes](https://datacite-metadata-schema.readthedocs.io/en/4.6/properties/contributor/) |

## BagIt (RFC 8493)

- Unless listed below, `field.*`, `schema`, `schema.*`, `record`, `record.*`, `collection`, `collection.*`, `note`, `history`, `workflow`, `workflow.*`: **none**. BagIt carries files and their checksums, not what is inside them
- Unless listed below, `citation.*`, `creator.*`: **none**. bag-info carries a contact, not a citation

| civex | Grade | Term | Lost, or why | Checked |
|---|---|---|---|---|
| `field.file` | exact | `payload file under data/` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `field.file_list` | exact | `payload files under data/` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `file` | exact | `a payload file under data/` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `file.sha256` | exact | `manifest-sha256.txt` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `file.filename` | lossy | `the path under data/` | the name alone: it becomes part of the path | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `file.size` | lossy | `Payload-Oxum` | a size per file; the bag has a total | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `file.media_type` | none |  | a bag has no media types | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `project` | exact | `a bag` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `project.id` | exact | `External-Identifier` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `bundle` | lossy | `a bag` | nothing of the files; a bag knows nothing of records | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `history` | none |  | a bag is one state, with no history | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `workflow` | none |  | a bag holds files, not what made them | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `note` | none |  | notes on records are civex's own | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release` | exact | `a bag` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.citation_file` | exact | `a payload file under data/` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.name` | none |  | bag-info has no version | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.title` | none |  | bag-info has no title | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.description` | exact | `External-Description` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.doi` | exact | `External-Identifier` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.created_at` | lossy | `Bagging-Date` | the time of day | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.published_at` | none |  | bag-info has no publication date | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.content_hash` | none |  | a bag checks files, not civex's records | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.bundle_sha256` | none |  | the bag holds the Civex copy (the bundle's allowlisted records), whose hash is its own | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.bundle_size` | none |  | the bag holds the Civex copy, not the bundle itself | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.scope` | none |  | which collections went in is civex's own | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.counts` | none |  | a bag counts bytes and files, not records | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.civex_version` | none |  | no reserved bag-info element names the software that made the data | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.withdrawn_at` | none |  | a bag does not say it was withdrawn | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.yanked_at` | none |  | a bag does not say it was yanked | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `citation.creators` | lossy | `Contact-Name` | ORCID, affiliation, and all but one author | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `citation.publisher` | exact | `Source-Organization` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |

## Darwin Core

- Unless listed below, `*`: **none**. Darwin Core names what a value means, not how it is stored or packaged; a field reaches it only through its term URI

| civex | Grade | Term | Lost, or why | Checked |
|---|---|---|---|---|
| `field.term` | exact | `the term's IRI, e.g. http://rs.tdwg.org/dwc/terms/eventDate` |  | not yet |
| `schema.term` | exact | `the class's IRI, e.g. http://rs.tdwg.org/dwc/terms/Occurrence` |  | not yet |

## civex's own properties

Where a standard has no place for something, civex writes it under its own name.

| Property | Carries |
|---|---|
| `civex:accept` | `field.file.restriction.accept`, `field.file_list.restriction.accept` |
| `civex:bbox` | `field.geo.restriction.bbox` |
| `civex:choices` | `field.string.restriction.choices` |
| `civex:collections` | `collection` |
| `civex:collections (description)` | `collection.description` |
| `civex:collections (id)` | `collection.id` |
| `civex:collections (name)` | `collection.name` |
| `civex:collections (scope)` | `collection.scope` |
| `civex:collections (timezone)` | `collection.timezone` |
| `civex:computed` | `field.formula` |
| `civex:contentHash` | `release.content_hash` |
| `civex:counts` | `release.counts` |
| `civex:decimals` | `field.formula.restriction.decimals` |
| `civex:default` | `field.default_value` |
| `civex:displayTemplate` | `schema.display_template` |
| `civex:expression` | `field.formula.restriction.expression` |
| `civex:file` | `field.file`, `field.file_list` |
| `civex:filenameTemplate` | `field.file.restriction.filename_template`, `field.file_list.restriction.filename_template` |
| `civex:fromFilename` | `field.date.restriction.from_filename`, `field.datetime.restriction.from_filename`, `field.float.restriction.from_filename`, `field.integer.restriction.from_filename`, `field.string.restriction.from_filename` |
| `civex:geojson` | `field.geo` |
| `civex:geometryTypes` | `field.geo.restriction.geometry_types` |
| `civex:id` | `field.id`, `schema.id` |
| `civex:kind` | `record.schema_id`, `schema`, `schema.name` |
| `civex:max` | `field.date.restriction.max`, `field.datetime.restriction.max` |
| `civex:maxSize` | `field.file.restriction.max_size`, `field.file_list.restriction.max_size` |
| `civex:min` | `field.date.restriction.min`, `field.datetime.restriction.min` |
| `civex:port` | `workflow.port.files`, `workflow.port.value` |
| `civex:ports` | `workflow.port` |
| `civex:precision` | `field.date.restriction.precision` |
| `civex:scope` | `collection.scope`, `release.scope` |
| `civex:targetSchema` | `field.reference.restriction.schema`, `field.reference_list.restriction.schema` |
| `civex:term` | `field.term`, `schema.term` |
| `civex:timezone` | `collection.timezone`, `field.datetime.restriction.timezone` |
| `civex:unit` | `field.float.restriction.unit`, `field.formula.restriction.unit` |
| `civex:unitCode` | `field.float.restriction.unit_code`, `field.formula.restriction.unit_code` |
| `civex:uploadToHost` | `field.file.restriction.upload_to_host`, `field.file_list.restriction.upload_to_host` |
| `civex:version` | `release.civex_version` |
