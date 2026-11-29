# Commenting and Contributing

These pages follow the STRATA documentation conventions.

- **Discuss through pull requests and issues.** Propose design changes as pull
  requests so reviewers can comment line by line. Open an issue for questions or
  missing topics, and link the page it relates to.
- **Summary first, detail second.** Each page opens with a plain-language summary
  and a diagram before going into detail.
- **Diagrams are Mermaid** in ordinary `mermaid` code fences. The draw.io network
  diagram on {doc}`network/index` is kept as a companion for detailed wiring.
- **Mark status.** Anything not agreed gets a `warning` admonition labeled
  *Draft* or *Unresolved*, and the open item is described where it applies.
- **Record decisions.** When a question is settled, update every affected page
  and remove the *Unresolved* note.

## Building the site locally

```bash
pip install tox
tox -e docs        # build HTML into docs/_build/html
tox -e live        # live-reloading preview at http://127.0.0.1:8000
tox -e linkcheck   # check external links
```
