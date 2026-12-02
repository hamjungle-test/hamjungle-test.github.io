# Hamiltonian Jungle

## Workflow

From the repository root:

```sh
source .venv/bin/activate
python -m pip install -e .

jungle preview reports/example.yaml
jungle apply reports/example.yaml
jungle build --show
jungle publish
```

- `preview`: validate the report and show its changes.
- `apply`: save the reviewed changes, back up originals, and archive the report.
- `build`: export the accepted catalogue to `.build/site/`.
- `--show`: open the exported homepage in Google Chrome on macOS.
- `publish`: ask `Are you sure? [y/n]`, back up `website/`, replace its HTML, and copy build assets. Other source files are kept.

Run preview again after changing a report or catalogue.
Each applied report needs a unique ID.

Publish requires a fresh, unchanged build. Backups use Sydney time and are saved
under `.backups/website/YYYY-MM-DD/HHMMSS-<id>/`; existing backups are never overwritten.
Failed replacements restore the previous website. Publish updates local files;
commit and push `website/` to `main` to trigger the GitHub Pages workflow.
The live site changes after deployment succeeds, with GitHub Pages configured to use GitHub Actions.

## File tree

```text
hamjungle/
├── pyproject.toml
├── requirements.txt
├── README.md
├── src/hamjungle/
│   ├── manage.py
│   ├── reports.py
│   ├── updates.py
│   ├── apply.py
│   ├── build.py
│   └── publish.py
├── data/
│   ├── schema.yaml
│   ├── problems.yaml
│   ├── complexity_classes.yaml
│   ├── references.yaml
│   ├── hamiltonians.yaml
│   ├── applied_reports.yaml
│   └── instances/<model-id>.yaml
├── reports/
│   ├── examples/
│   └── applied/
├── templates/
├── website/
│   ├── index.html
│   ├── heisenberg.html
│   ├── glossary.html
│   ├── about.html
│   └── media/
├── .build/
│   ├── previews/<report-id>/
│   └── site/index.html
├── .backups/
└── .venv/
```

## Reading the Python code

Start with `src/hamjungle/manage.py`: it connects the four terminal commands to
their implementations. The code follows the same sequence as the workflow:

| Module         | Responsibility                                                                          |
| -------------- | --------------------------------------------------------------------------------------- |
| `manage.py`    | Read terminal arguments and display previews and command results.                       |
| `yaml_io.py`   | Read YAML safely, rejecting duplicate keys.                                             |
| `catalogue.py` | Load the shared catalogues and model instance files.                                    |
| `updates.py`   | Check field values, references and problem constraints.                                 |
| `reports.py`   | Prepare additions and updates together in memory, then validate their links.            |
| `apply.py`     | Check the preview receipt, back up files, save changes and recover from write failures. |
| `build.py`     | Render templates, copy static assets and check the exported site's local links.         |
| `publish.py`   | Confirm local publication, back up `website/` and replace it with the reviewed build.   |
| `constants.py` | Define shared record kinds, identifier rules and terminal colours.                      |

A **catalogue** is a dictionary containing lists of records, grouped by kind
(for example, `catalogue['references']`). A **candidate** is a separate working
copy with all proposed changes. A **prepared change** describes one record using
`kind`, `id`, `before` and `after`; additions also have `operation: add` and
`before: null`. Preparing changes does not save them.

The main website builder uses YAML and the templates in `templates/`.
`website/build_references.py` is an older, separate JSON-based bibliography
builder; it is not called by `jungle build` or the deployment workflow.

If copying this project to another directory, recreate the virtual environment
and install this checkout with `python -m pip install -e .`. A copied `.venv`
can still point to its original directory.

## GitHub Pages and the custom domain

`.github/` contains instructions for GitHub itself. Its `workflows/` directory
holds GitHub Actions workflows: automated tasks that run on GitHub's servers.
It belongs at the repository root, alongside `website/`, `src/` and `data/`.

This repository's `.github/workflows/pages.yml` already publishes `website/`:

1. A push to `main` that changes `website/` or the workflow starts the workflow.
2. GitHub installs the Python package and checks links in `website/`.
3. `actions/upload-pages-artifact` packages `website/` as the site's root.
4. The deployment job sends that package to GitHub Pages. Pull requests run
   validation but do not deploy. The workflow can also be started manually.

Consequently, `website/index.html` is served at `https://hamiltonianjungle.xyz/`,
and `website/about.html` at `https://hamiltonianjungle.xyz/about.html`. There is no
`/website/` segment in the public address. The workflow uploads the contents of
`website/`; the repository's top-level Python source and catalogues are outside
that upload. The workflow checks the already-published HTML; it does not run
`jungle build`, so data changes still need the local build/publish steps above.

On GitHub, open the actual hosting repository's **Settings → Pages → Build and
deployment → Source** and select **GitHub Actions**. The existing workflow is
sufficient; you do not need to add a second one. Publishing directly from a
branch offers only the repository root or `docs/`; using the existing Actions
workflow is what allows the `website/` directory to be used instead.
See [GitHub's publishing-source instructions](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site).

Your `.xyz` domain is the site's public address. Its connection to GitHub Pages
is configured through **Settings → Pages → Custom domain** and the DNS records
at your domain provider. Moving HTML into `website/` does not itself require
different DNS records. With a custom Actions workflow, GitHub ignores `CNAME`
files; keep the domain configured in Pages settings. See
[GitHub's custom-domain instructions](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site).

These are setup instructions for the hosting repository; this local checkout
does not establish its current GitHub Pages settings or DNS configuration.

## Reports

Every report requires `submission_version: 1` (int), `id` (str), and `add`, `update`, or both. `description` (str) is optional.

Both operations accept nonempty lists under `problems`, `complexity_classes`, `references`, `hamiltonians`, and `results`.

- `add`: complete new records with unused IDs.
- `update`: existing IDs plus the fields to replace. Omitted fields stay unchanged; supplied lists and mappings replace the whole field.
- Records can reference existing records or additions in the same report, in any order.
- The same record cannot appear in both operations.
- Report, problem, model, and result IDs use lower-kebab-case. Class and reference IDs may contain punctuation.

### Fields and types

`str?` and `int?` mean the value may be `null`. Required nullable fields must still be supplied. Rules are defined in `data/schema.yaml`.

For the first four record types below, **update accepts every listed field except `id` and fields marked add-only**. Updates require only `id` and at least one change.

| Record type          | Required for add                                                                                                                                                                       | Optional for add                                                                                                                                                          |
| -------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `problems`           | `id: str`, `long_name: str`, `abbrev: str`, `category: str`, `instance_description: list[str]`, `problem_statement: str`, `has_reductions: bool`, `extra_fields: list[object]`         | `parent_problem: str?`, `summary: str`, `expected_complexity: str?`, `display_order: int`                                                                                 |
| `complexity_classes` | `id: str`, `name: str`, `long_name: str`, `description: str`, `quantifiers: list[str]`                                                                                                 | `display_order: int`, `anchor: str` (add-only)                                                                                                                            |
| `references`         | `id: str`, `authors: list[str]`, `title: str`, `venue: str?`, `venue_type: str`, `year: int?`, `doi: str?`, `url: str?`, `arxiv: str?`                                                 | `notes: str`, `stub: bool`, `anchor: str` (add-only)                                                                                                                      |
| `hamiltonians`       | `id: str`, `long_name: str`, `locality: int or str`, `particle_type: str`, `equation: str`, `description: str`, `tags: list[str]`                                                      | `nav_name: str`, `home_name: str`, `home_description: str`, `home_tags: list[str]`, `home_order: int`, `problem_labels: dict[str, str]`, `instances_file: str` (add-only) |
| `results`            | `schema_version: str` (`'2.0'`), `id: str`, `hamiltonian_model: str`, `name: str`, `equation: str`, `problem: str`, `result: object`, `references: list[str]`, `conditions: list[str]` | `techniques: list[str]`, `extras: object`, `tags: list[str]`, `notes: str`, `problem_label: str`                                                                          |

**Result updates accept only:** `name`, `equation`, `conditions`, `techniques`, `tags`, and `notes`.

Additional constraints:

- `result` requires `statement: str`, `complexity_class: str?`, and `result_type: str`.
- `result_type`: `complete`, `hard`, `membership`, `algorithm`, `inapprox`, `decidable`, `other`.
- `category`: `decision`, `optimization`, `sampling`, `counting`, `learning`, `connectivity`, `simulation`, `approximation`.
- `venue_type`: `journal`, `conference`, `book`, `thesis`, `preprint`, `talk`, `private`.
- Non-stub references require a positive integer `year` and nonempty `authors`. Use `stub: true` for an unknown year. Non-null `url` values require HTTP or HTTPS.
- Results require at least one reference. Model, problem, reference, and complexity-class links must resolve. Problem parents cannot form cycles.
- `display_order` and `home_order` are nonnegative integers; numeric `locality` is at least 1.
- `problem_labels` maps problem IDs to labels. If supplied, `instances_file` must be `instances/<model-id>.yaml`.
- Each `extra_fields` entry requires `key: str` and `type: str`; optional fields are `description: str` and `schema: dict[str, str]`. Types: `string`, `integer`, `number`, `boolean`, `array`, `object`. Schema descriptors also accept `array<string>`.
- `has_reductions` must match whether `extra_fields` declares `reductions`. Result `extras` must follow its problem's declarations. `extras.reductions` contains `from`, `to`, `other`, and optional `note` lists of strings.

## Examples

Each example is an independent report. Replace placeholder text and IDs before use.

### Single update

```yaml
submission_version: 1
id: example-single-update
update:
  results:
    - id: lh-heis-101
      name: example name
```

### Several updates to different attributes

```yaml
submission_version: 1
id: example-several-updates
update:
  results:
    - id: lh-heis-101
      name: example name
      tags: [example tag1, example tag2]
      notes: example notes
  problems:
    - id: local-hamiltonian
      summary: example summary
  complexity_classes:
    - id: QMA
      description: example description
  references:
    - id: SV09
      title: example title
  hamiltonians:
    - id: heisenberg
      home_description: example description
```

### Single add

```yaml
submission_version: 1
id: example-single-add
add:
  complexity_classes:
    - id: ExampleClass
      name: example name
      long_name: example long name
      description: example description
      quantifiers: [example quantifier]
```

### Several adds and updates

```yaml
submission_version: 1
id: example-adds-and-updates
add:
  complexity_classes:
    - id: ExampleClass
      name: example name
      long_name: example long name
      description: example description
      quantifiers: []
  references:
    - id: ExampleRef
      authors: [example author]
      title: example title
      venue: example venue
      venue_type: preprint
      year: 2026
      doi: null
      url: null
      arxiv: null
  results:
    - schema_version: "2.0"
      id: lh-heis-999
      hamiltonian_model: heisenberg
      name: example name
      equation: '$H = \sum_j h_j$'
      problem: local-hamiltonian
      result:
        statement: example statement
        complexity_class: ExampleClass
        result_type: other
      references: [ExampleRef]
      conditions: [example condition]
      tags: [example tag1, example tag2]
update:
  results:
    - id: lh-heis-101
      notes: example notes
  hamiltonians:
    - id: heisenberg
      home_description: example description
```
