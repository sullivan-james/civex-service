# Open standards

<!-- Generated from src/civex/domain/crosswalk/registry.yaml by
     docs/_gen/standards.py: edit the registry, not this page. -->

What each open standard does with each part of a civex project. *Supported* standards are ones civex reads or writes.

| Standard | Version | Supported |
|---|---|---|
| [Frictionless Data Package and Table Schema](https://datapackage.org/) | 2.0 | not yet |
| [JSON Schema](https://json-schema.org/draft/2020-12) | 2020-12 | not yet |
| [RO-Crate](https://www.researchobject.org/ro-crate/) | 1.2 | not yet |
| [DataCite Metadata Schema](https://datacite-metadata-schema.readthedocs.io/en/4.6/) | 4.6 | not yet |
| [BagIt (RFC 8493)](https://www.rfc-editor.org/rfc/rfc8493) | 1.0 | not yet |
| [Darwin Core](https://dwc.tdwg.org/) | 2023-09-18 | not yet |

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
| `field.file_list` | lossy | `type: list of paths` `civex:file` | the column holds paths, not files | [yes](https://datapackage.org/standard/table-schema/) |
| `field.reference` | exact | `foreignKeys to the target table's id` | needs the target kind exported as a table with an id column | [yes](https://datapackage.org/standard/table-schema/) |
| `field.reference_list` | lossy | `type: list` | foreign keys hold one value, so no key check | [yes](https://datapackage.org/standard/table-schema/) |
| `field.url` | exact | `type: string, format: uri` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.tags` | exact | `type: list, itemType: string` |  | [yes](https://datapackage.org/standard/table-schema/) |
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
| `field.datetime.restriction.min` | exact | `constraints.minimum` | the audit graded date and date-time bounds together as lossy; an instant compares exactly | not yet |
| `field.datetime.restriction.max` | exact | `constraints.maximum` | the audit graded date and date-time bounds together as lossy; an instant compares exactly | not yet |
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
| `field.reference_list.restriction.schema` | extension | `civex:targetSchema` | a list column can't carry a foreign key | [yes](https://datapackage.org/standard/table-schema/) |
| `field.formula.restriction.expression` | extension | `civex:expression` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.formula.restriction.result` | exact | `the column's type` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.formula.restriction.decimals` | extension | `civex:decimals` | how the value is rounded when shown | [yes](https://datapackage.org/standard/table-schema/) |
| `field.id` | extension | `civex:id` | a field descriptor may carry extra properties | [yes](https://datapackage.org/standard/table-schema/) |
| `field.name` | exact | `name` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.label` | exact | `title` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.required` | exact | `constraints.required` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.default_value` | extension | `civex:default` | Table Schema has no default | [yes](https://datapackage.org/standard/table-schema/) |
| `field.position` | exact | `the order of fields` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.description` | exact | `description` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `field.term` | extension | `civex:term` | rdfType names a class, not a property | [yes](https://datapackage.org/standard/table-schema/) |
| `unit.ucum` | extension | `civex:unitCode` | Table Schema has no unit property | [yes](https://datapackage.org/standard/table-schema/) |
| `schema` | exact | `a Data Resource with type: table and a schema` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `schema.id` | extension | `civex:id` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `schema.name` | exact | `name (of the resource)` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `schema.label` | exact | `title` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `schema.description` | exact | `description` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `schema.parent_id` | exact | `foreignKeys on parent_record_id to the parent kind's table` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `schema.display_template` | extension | `civex:displayTemplate` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `schema.unique_keys` | exact | `uniqueKeys` | the key must include parent_record_id (or the collection for top-level records), as civex scopes it; without it the key is stricter than civex | [yes](https://datapackage.org/standard/table-schema/) |
| `schema.charts` | none |  | charts are civex's own | not yet |
| `collection` | lossy | `a Data Package per collection, or a collection column` | collections as a level above tables in one package | [yes](https://datapackage.org/standard/data-package/) |
| `collection.id` | extension | `civex:id` |  | not yet |
| `collection.name` | exact | `name (of the package)` |  | [yes](https://datapackage.org/standard/data-package/) |
| `collection.description` | exact | `description (of the package)` |  | [yes](https://datapackage.org/standard/data-package/) |
| `collection.timezone` | extension | `civex:timezone` |  | [yes](https://datapackage.org/standard/data-package/) |
| `collection.scope` | extension | `civex:scope` |  | [yes](https://datapackage.org/standard/data-package/) |
| `record` | exact | `a row` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `record.id` | exact | `an id column, type: string, format: uuid` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `record.iri` | extension | `civex:iri` |  | not yet |
| `record.dataset_id` | lossy | `the package, or a collection column` | collections as a level above tables in one package | [yes](https://datapackage.org/standard/data-package/) |
| `record.schema_id` | exact | `which resource (table) the row is in` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `record.parent_record_id` | exact | `a parent_record_id column with foreignKeys` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `record.created_at` | exact | `a created_at column, type: datetime` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `record.updated_at` | exact | `an updated_at column, type: datetime` |  | [yes](https://datapackage.org/standard/table-schema/) |
| `record.missing_value` | exact | `missingValues` | civex writes a blank | [yes](https://datapackage.org/standard/table-schema/) |
| `file` | exact | `a Data Resource with path` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `file.sha256` | exact | `hash (sha256:...)` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `file.filename` | lossy | `path` | the name alone: it becomes part of the path | [yes](https://datapackage.org/standard/data-resource/) |
| `file.size` | exact | `bytes` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `file.media_type` | exact | `mediatype` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `project` | exact | `a Data Package` |  | [yes](https://datapackage.org/standard/data-package/) |
| `project.id` | exact | `id` | a globally unique identifier such as a UUID | [yes](https://datapackage.org/standard/data-package/) |
| `bundle` | lossy | `a zipped Data Package` | notes, views, charts, workflows and history: a bundle is civex's lossless form | not yet |
| `history` | none |  | a package is one state, with no history | not yet |
| `workflow` | none |  | workflows are civex's own | not yet |
| `note` | none |  | notes on records are civex's own | not yet |
| `release` | exact | `a Data Package` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.citation` | none |  | CITATION.cff and the citation text are worked out from the release; they travel beside the package | not yet |
| `release.name` | exact | `version` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.title` | exact | `title` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.description` | exact | `description` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.authors` | lossy | `contributors (roles: creator)` | given and family names are guessed from one name; an ORCID becomes path | [yes](https://datapackage.org/standard/data-package/) |
| `release.licence` | lossy | `licenses` | free text: only a recognised licence gets a name and path | [yes](https://datapackage.org/standard/data-package/) |
| `release.doi` | exact | `id` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.keywords` | exact | `keywords` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.created_at` | exact | `created` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.published_at` | none |  | a package says when it was made (release.created_at), not when it was published | not yet |
| `release.content_hash` | extension | `civex:contentHash` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.bundle_sha256` | exact | `hash of the bundle's resource` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `release.bundle_size` | exact | `bytes of the bundle's resource` |  | [yes](https://datapackage.org/standard/data-resource/) |
| `release.scope` | extension | `civex:scope` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.counts` | extension | `civex:counts` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.civex_version` | extension | `civex:version` |  | [yes](https://datapackage.org/standard/data-package/) |
| `release.withdrawn_at` | none |  | a package does not say it was withdrawn | not yet |
| `release.yanked_at` | none |  | a package does not say it was yanked | not yet |

## JSON Schema

- Unless listed below, `collection`, `collection.*`, `release`, `release.*`, `project`, `bundle`, `history`, `workflow`, `note`: **none**. JSON Schema describes the shape of values, not a set of records or a published work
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
| `field.file_list` | lossy | `type: array of strings (paths)` | the files themselves | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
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
| `field.date.restriction.min` | extension | `civex:min` | no keyword bounds a date | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.date.restriction.max` | extension | `civex:max` | no keyword bounds a date | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.datetime.restriction.min` | extension | `civex:min` | no keyword bounds a date-time | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.datetime.restriction.max` | extension | `civex:max` | no keyword bounds a date-time | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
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
| `field.reference_list.restriction.schema` | none |  | no keyword links one document's values to another's | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.formula.restriction.expression` | extension | `civex:expression` |  | not yet |
| `field.formula.restriction.result` | exact | `type` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.formula.restriction.decimals` | extension | `civex:decimals` |  | not yet |
| `field.id` | extension | `civex:id` |  | not yet |
| `field.name` | exact | `the property's key` |  | not yet |
| `field.label` | exact | `title` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.required` | exact | `required` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.default_value` | exact | `default` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.position` | lossy | `properties` | the order: an object's keys have none | not yet |
| `field.description` | exact | `description` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `field.term` | extension | `civex:term` |  | not yet |
| `unit.ucum` | extension | `civex:unitCode` |  | not yet |
| `schema` | exact | `a $defs entry` |  | not yet |
| `schema.id` | extension | `civex:id` |  | not yet |
| `schema.name` | exact | `the $defs key` |  | not yet |
| `schema.label` | exact | `title` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `schema.description` | exact | `description` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `schema.parent_id` | lossy | `$defs` | which kind goes inside which | not yet |
| `schema.display_template` | extension | `civex:displayTemplate` |  | not yet |
| `schema.unique_keys` | lossy | `uniqueItems` | uniqueness over chosen fields | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `schema.charts` | none |  | charts are civex's own | not yet |
| `record` | exact | `an instance` |  | not yet |
| `record.id` | exact | `format: uuid` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `record.dataset_id` | none |  | a schema says nothing of which set a value belongs to | not yet |
| `record.schema_id` | exact | `which $defs entry it fits` |  | not yet |
| `record.parent_record_id` | lossy | `type: string, format: uuid` | that the id must be the parent's | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `record.created_at` | exact | `format: date-time` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `record.updated_at` | exact | `format: date-time` |  | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `record.missing_value` | lossy | `null, or the key left out` | the two are one in civex | [yes](https://json-schema.org/draft/2020-12/json-schema-validation) |
| `project.id` | exact | `$id` |  | not yet |

## RO-Crate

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
| `field.file` | exact | `File data entity` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `field.file_list` | exact | `hasPart, one File each` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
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
| `unit.ucum` | extension | `unitCode` | schema.org PropertyValue | not yet |
| `schema` | extension | `civex:kind` | RO-Crate has no model of tables | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `schema.id` | extension | `identifier` |  | not yet |
| `schema.name` | extension | `civex:kind` |  | not yet |
| `schema.label` | exact | `name` |  | not yet |
| `schema.description` | exact | `description` |  | not yet |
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
| `record.dataset_id` | exact | `hasPart (from the collection's Dataset)` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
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
| `project` | exact | `the Root Data Entity` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `project.id` | exact | `identifier` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `bundle` | lossy | `a zipped crate` | notes, views, charts and history: a bundle is civex's lossless form | not yet |
| `history` | lossy | `CreateAction / UpdateAction` | history is pruned after a time, so it is not exported as provenance | not yet |
| `workflow` | extension | `Workflow RO-Crate profile` | a later sub-phase writes the workflow manifest | not yet |
| `note` | extension | `comment` |  | not yet |
| `release` | exact | `the Root Data Entity` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.citation` | none |  | CITATION.cff travels beside the crate as a file | not yet |
| `release.name` | exact | `version` |  | not yet |
| `release.title` | exact | `name` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.description` | exact | `description` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.authors` | exact | `author: Person with ORCID @id, affiliation` |  | not yet |
| `release.licence` | lossy | `license` | free text: only a recognised licence gets a URL | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.doi` | exact | `identifier` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.keywords` | exact | `keywords` |  | not yet |
| `release.created_at` | exact | `datePublished` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/root-data-entity.html) |
| `release.published_at` | lossy | `datePublished` | kept apart from when it was made | not yet |
| `release.content_hash` | extension | `civex:contentHash` | no standard term for a hash of the content as a whole | not yet |
| `release.bundle_sha256` | extension | `sha256` |  | not yet |
| `release.bundle_size` | exact | `contentSize` |  | [yes](https://www.researchobject.org/ro-crate/specification/1.2/data-entities.html) |
| `release.scope` | extension | `civex:scope` |  | not yet |
| `release.counts` | extension | `civex:counts` |  | not yet |
| `release.civex_version` | extension | `civex:version` |  | not yet |
| `release.withdrawn_at` | none |  | a crate does not say it was withdrawn | not yet |
| `release.yanked_at` | none |  | a crate does not say it was yanked | not yet |

## DataCite Metadata Schema

- Unless listed below, `field.*`, `schema`, `schema.*`, `record`, `record.*`, `collection`, `collection.*`, `note`, `history`, `workflow`: **none**. DataCite describes a whole work; it has no model of tables, fields or records
- Unless listed below, `file`, `file.*`: **none**. DataCite has sizes and formats for the whole work only

| civex | Grade | Term | Lost, or why | Checked |
|---|---|---|---|---|
| `field.geo` | lossy | `GeoLocation` | a geometry per record; only a box, point or polygon for the whole work | not yet |
| `project` | exact | `the resource (ResourceType Dataset)` |  | not yet |
| `project.id` | exact | `AlternateIdentifier` |  | not yet |
| `bundle` | none |  | a bundle is a file of the work, not metadata | not yet |
| `release` | exact | `the resource (ResourceType Dataset)` |  | not yet |
| `release.citation` | none |  | a citation is worked out from DataCite's own fields | not yet |
| `release.name` | exact | `Version` |  | not yet |
| `release.title` | exact | `Title` |  | not yet |
| `release.description` | exact | `Description (Abstract)` |  | not yet |
| `release.authors` | lossy | `Creator (nameIdentifier, affiliation)` | given and family names are guessed from one name | not yet |
| `release.licence` | lossy | `Rights (rightsIdentifier SPDX)` | free text: only a recognised licence gets an SPDX id | not yet |
| `release.doi` | exact | `Identifier (DOI)` |  | not yet |
| `release.keywords` | exact | `Subject` |  | not yet |
| `release.created_at` | exact | `Date (dateType Created)` |  | not yet |
| `release.published_at` | exact | `PublicationYear and Date (dateType Issued)` |  | not yet |
| `release.content_hash` | lossy | `AlternateIdentifier (type other)` | how the hash is worked out | not yet |
| `release.bundle_sha256` | none |  | DataCite lists no checksums | not yet |
| `release.bundle_size` | lossy | `Size` | it is free text | not yet |
| `release.scope` | none |  | which collections went in is civex's own | not yet |
| `release.counts` | lossy | `Size` | it is free text | not yet |
| `release.civex_version` | none |  | the software that made a release is not part of its metadata | not yet |
| `release.withdrawn_at` | lossy | `the DOI's state` | when, and why | not yet |
| `release.yanked_at` | lossy | `the DOI's state` | when, and why | not yet |

## BagIt (RFC 8493)

- Unless listed below, `field.*`, `schema`, `schema.*`, `record`, `record.*`, `collection`, `collection.*`, `note`, `history`, `workflow`: **none**. BagIt carries files and their checksums, not what is inside them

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
| `bundle` | lossy | `a bag` | nothing of the files; a bag knows nothing of records | not yet |
| `history` | none |  | a bag is one state, with no history | not yet |
| `workflow` | none |  | a bag holds files, not what made them | not yet |
| `note` | none |  | notes on records are civex's own | not yet |
| `release` | exact | `a bag` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.citation` | none |  | CITATION.cff travels as a tag file | not yet |
| `release.name` | none |  | bag-info has no version | not yet |
| `release.title` | none |  | bag-info has no title | not yet |
| `release.description` | exact | `External-Description` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.authors` | lossy | `Contact-Name` | ORCID, affiliation, and all but one author | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.licence` | none |  | bag-info has no licence | not yet |
| `release.doi` | exact | `External-Identifier` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.keywords` | none |  | bag-info has no keywords | not yet |
| `release.created_at` | lossy | `Bagging-Date` | the time of day | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.published_at` | none |  | bag-info has no publication date | not yet |
| `release.content_hash` | none |  | a bag checks files, not civex's records | not yet |
| `release.bundle_sha256` | exact | `manifest-sha256.txt` |  | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.bundle_size` | lossy | `Payload-Oxum` | a size per file; the bag has a total | [yes](https://www.rfc-editor.org/rfc/rfc8493) |
| `release.scope` | none |  | which collections went in is civex's own | not yet |
| `release.counts` | none |  | a bag counts bytes and files, not records | not yet |
| `release.civex_version` | extension | `Bag-Software-Agent` | a field bag-info allows by convention | not yet |
| `release.withdrawn_at` | none |  | a bag does not say it was withdrawn | not yet |
| `release.yanked_at` | none |  | a bag does not say it was yanked | not yet |

## Darwin Core

- Unless listed below, `*`: **none**. Darwin Core names what a value means, not how it is stored or packaged; a field reaches it only through its term URI

| civex | Grade | Term | Lost, or why | Checked |
|---|---|---|---|---|
| `field.term` | exact | `the term's IRI, e.g. http://rs.tdwg.org/dwc/terms/eventDate` |  | not yet |

## civex's own properties

Where a standard has no place for something, civex writes it under its own name.

| Property | Carries |
|---|---|
| `civex:accept` | `field.file.restriction.accept`, `field.file_list.restriction.accept` |
| `civex:bbox` | `field.geo.restriction.bbox` |
| `civex:choices` | `field.string.restriction.choices` |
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
| `civex:id` | `collection.id`, `field.id`, `schema.id` |
| `civex:iri` | `record.iri` |
| `civex:kind` | `record.schema_id`, `schema`, `schema.name` |
| `civex:max` | `field.date.restriction.max`, `field.datetime.restriction.max` |
| `civex:maxSize` | `field.file.restriction.max_size`, `field.file_list.restriction.max_size` |
| `civex:min` | `field.date.restriction.min`, `field.datetime.restriction.min` |
| `civex:precision` | `field.date.restriction.precision` |
| `civex:scope` | `collection.scope`, `release.scope` |
| `civex:targetSchema` | `field.reference.restriction.schema`, `field.reference_list.restriction.schema` |
| `civex:term` | `field.term` |
| `civex:timezone` | `collection.timezone`, `field.datetime.restriction.timezone` |
| `civex:unit` | `field.float.restriction.unit`, `field.formula.restriction.unit` |
| `civex:unitCode` | `unit.ucum` |
| `civex:uploadToHost` | `field.file.restriction.upload_to_host`, `field.file_list.restriction.upload_to_host` |
| `civex:version` | `release.civex_version` |

Coming to civex: `field.description`, `field.term`, `unit.ucum`, `record.iri`, `project.id`.
