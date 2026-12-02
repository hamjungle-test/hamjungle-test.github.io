# Hamiltonian Jungle — Schema v2.0

This directory contains the redesigned data layer for the Hamiltonian Jungle website.
All data is stored as UTF-8 JSON. LaTeX strings use standard double-backslash escaping.

---

## Directory Layout

```
updated/
├── data/
│   ├── schema.json              # Machine-readable schema definitions
│   ├── problems.json            # Problem definitions + per-problem field metadata
│   ├── complexity_classes.json  # Complexity class definitions
│   ├── references.json          # Bibliographic references
│   ├── hamiltonians.json        # Hamiltonian model catalog
│   └── instances/
│       ├── 2-local-pauli.json
│       ├── k-local.json
│       ├── stoquastic.json
│       ├── commuting.json
│       ├── ising.json
│       ├── heisenberg.json
│       ├── fermi-hubbard.json
│       ├── bose-hubbard.json
│       ├── qudit.json
│       ├── weakly-interacting.json
│       ├── electronic-structure.json
│       └── 3-local.json
└── SCHEMA.md                    # This file
```

---

## Instance Schema

Each entry in an `instances/*.json` file represents a single complexity result
for a specific Hamiltonian model under a specific problem formulation.

```json
{
  "schema_version": "2.0",
  "id": "lh-2lh-004",
  "hamiltonian_model": "2-local-pauli",
  "name": "The 2-local Hamiltonian",
  "equation": "$\\displaystyle\\sum_{e\\in E} H_e + \\displaystyle\\sum_{v\\in V}H_v$",
  "problem": "local-hamiltonian",
  "result": {
    "statement": "QMA-complete",
    "complexity_class": "QMA",
    "result_type": "complete"
  },
  "references": ["OT08"],
  "conditions": ["2-local interactions", "$G = (V,E)$ representing a spatially sparse graph"],
  "techniques": ["3-to-2 local gadget"],
  "extras": {
    "reductions": {
      "from": ["5-local Hamiltonian on a spatially sparse graph"],
      "to": ["2-local Hamiltonian on planar graph"]
    }
  },
  "tags": ["2-local", "sparse-graph", "pauli"],
  "notes": ""
}
```

### Field Reference

| Field               | Type            | Required | Notes                                           |
| ------------------- | --------------- | -------- | ----------------------------------------------- |
| `schema_version`    | string          | Yes      | Always `"2.0"`                                  |
| `id`                | string          | Yes      | Format: `{problem_abbrev}-{model_abbrev}-{NNN}` |
| `hamiltonian_model` | string          | Yes      | Links to a key in `hamiltonians.json`           |
| `name`              | string          | Yes      | Human-readable name of the Hamiltonian          |
| `equation`          | string          | Yes      | LaTeX equation                                  |
| `problem`           | string          | Yes      | Problem ID, links to `problems.json`            |
| `result`            | object          | Yes      | See Result Object below                         |
| `references`        | array\<string\> | Yes      | One or more IDs from `references.json`          |
| `conditions`        | array\<string\> | Yes      | Assumptions/parameters for the result           |
| `techniques`        | array\<string\> | No       | Proof techniques employed                       |
| `extras`            | object          | No       | Problem-specific fields (see below)             |
| `tags`              | array\<string\> | No       | Free-text tags for filtering/search             |
| `notes`             | string          | No       | Miscellaneous notes                             |

### Result Object

| Field              | Type           | Notes                                                                                   |
| ------------------ | -------------- | --------------------------------------------------------------------------------------- |
| `statement`        | string         | Display string, e.g. `"QMA-complete"`                                                   |
| `complexity_class` | string \| null | Machine-readable class ID; `null` for algo results                                      |
| `result_type`      | string         | One of: `complete`, `hard`, `membership`, `algorithm`, `inapprox`, `decidable`, `other` |

### ID Convention

```
{problem_abbrev}-{model_abbrev}-{NNN}
```

**Problem abbreviations:**

| Abbrev       | Problem                                |
| ------------ | -------------------------------------- |
| `lh`         | Local Hamiltonian                      |
| `lhp`        | Local Hamiltonian (legacy stoq prefix) |
| `clh`        | Commuting Local Hamiltonian            |
| `slh`        | Local Stoquastic Hamiltonian           |
| `glh`        | Guided Local Hamiltonian               |
| `gplh`       | Guided Pinned Local Hamiltonian        |
| `gblh`       | Guidable Local Hamiltonian             |
| `plh`        | Pinned Local Hamiltonian               |
| `pclh`       | Pinned Commuting Local Hamiltonian     |
| `sslh`       | Succinct State Local Hamiltonian       |
| `gsc`        | Ground State Connectivity              |
| `pf` / `pfp` | Partition Function                     |
| `mc`         | Max-Cut                                |
| `qmc`        | Quantum Max-Cut                        |
| `qmcs`       | Quantum Max-Cut (spin-S)               |
| `qmcps`      | Quantum Max-Cut (Product State)        |
| `qmcepr`     | Quantum Max-Cut (EPR)                  |
| `apxsim`     | Approximate Simulation                 |
| `eps`        | Extremal Product State                 |
| `egs`        | Extremal Gaussian State                |
| `hl`         | Hamiltonian Learning                   |
| `eo`         | Equilibrium Observable                 |
| `as`         | Approximate Sampling                   |

**Model abbreviations:**

| Abbrev | Model                |
| ------ | -------------------- |
| `2lh`  | 2-local Pauli        |
| `klh`  | k-local (general)    |
| `3lh`  | 3-local              |
| `stoq` | Stoquastic           |
| `comm` | Commuting            |
| `isi`  | Ising                |
| `heis` | Heisenberg           |
| `fh`   | Fermi-Hubbard        |
| `bh`   | Bose-Hubbard         |
| `qdh`  | Qudit                |
| `wi`   | Weakly-Interacting   |
| `elst` | Electronic Structure |

---

## Problem-Specific Extra Fields (`extras`)

The `extras` object contains fields that are only meaningful for certain problem types.
Whether a problem uses extras is declared in `problems.json` via `extra_fields`.

### `reductions` (for decision problems with a known reduction chain)

Only present when the problem has `"has_reductions": true` in `problems.json`.

```json
"extras": {
  "reductions": {
    "from": ["Description of what this reduces FROM"],
    "to": ["Description of what this reduces TO"],
    "other": ["Any reduction notes that don't fit from/to"]
  }
}
```

---

## problems.json Schema

```json
{
  "id": "local-hamiltonian",
  "long_name": "Local Hamiltonian",
  "abbrev": "lh",
  "category": "decision",
  "parent_problem": null,
  "instance_description": ["..."],
  "problem_statement": "...",
  "expected_complexity": "QMA",
  "has_reductions": true,
  "extra_fields": [
    {
      "key": "reductions",
      "type": "object",
      "description": "Reduction chain showing relative hardness",
      "schema": {
        "from": "array<string>",
        "to": "array<string>",
        "other": "array<string>"
      }
    }
  ]
}
```

**Category values:** `decision`, `optimization`, `sampling`, `counting`, `learning`,
`connectivity`, `simulation`, `approximation`

---

## complexity_classes.json Schema

```json
{
  "id": "QMA",
  "name": "QMA",
  "long_name": "Quantum Merlin-Arthur",
  "description": "...",
  "quantifiers": ["...", "..."]
}
```

---

## references.json Schema

```json
{
  "id": "KKR05",
  "authors": ["Julia Kempe", "Alexei Kitaev", "Oded Regev"],
  "title": "The Complexity of the Local Hamiltonian Problem",
  "venue": "SIAM Journal on Computing",
  "venue_type": "journal",
  "year": 2005,
  "doi": "10.1137/S0097539704445226",
  "url": "https://doi.org/10.1137/S0097539704445226",
  "arxiv": null,
  "notes": ""
}
```

**Venue type values:** `journal`, `conference`, `book`, `thesis`, `preprint`, `talk`, `private`

---

## hamiltonians.json Schema

```json
{
  "id": "heisenberg",
  "long_name": "Heisenberg Hamiltonian",
  "locality": 2,
  "particle_type": "qubit",
  "equation": "...",
  "description": "...",
  "tags": ["spin-system", "pauli", "2-local"]
}
```

---

## Submitting a New Result

To add a new result, you need to:

1. **Identify the Hamiltonian model** — find the matching file in `instances/`, or propose a new model.
2. **Check if the problem exists** — verify the problem ID is in `problems.json`. Add it if not.
3. **Check if the reference exists** — find or add it in `references.json`.
4. **Assign an ID** — use the next sequential ID for the `{problem_abbrev}-{model_abbrev}` combination.
5. **Add the instance** — append to the relevant `instances/*.json` file.

Mandatory fields: `schema_version`, `id`, `hamiltonian_model`, `name`, `equation`,
`problem`, `result`, `references`, `conditions`.
