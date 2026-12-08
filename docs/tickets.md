# Ticket management

Cookmarks uses [GitHub Issues](https://github.com/elgrove/cookmarks/issues) for
tickets, implementation plans and discussion. The private
[Cookmarks Project](https://github.com/users/elgrove/projects/3) holds status and priority. Both belong to the
`elgrove` account.

## Read and update tickets

Use `gh` for GitHub actions. Specify `--repo elgrove/cookmarks` when the current
directory does not identify this repository. Read the issue description and all
comments before planning or implementation. Check for an existing issue before
creating one. Add new issues to the Cookmarks Project.

Issue state and Project fields are separate. Opening or closing an issue does
not replace an update to its Project Status. Use `gh project` (needs the
`project` token scope: `gh auth refresh -s project`) or `gh api graphql` to read
or update Project fields. Discover the Project and field IDs from user
`elgrove`, Project number `3`; field option IDs are API values, not
names.

## Status and priority

| Project Status | Meaning |
| --- | --- |
| Inbox | A new ticket that has not had a quick review |
| Needs planning | The work needs a plan and no plan is agreed |
| Later | Valid work with an agreed plan, or work that needs no plan, that is not happening now |
| Todo | The work is ready to start; its plan is agreed or the task is small and clear |
| In progress | Implementation is active |
| In review | A pull request is ready for review |
| Done | The source work is merged |
| Parked | Work kept for reference and not under consideration now |

New quick captures start in Inbox. A quick review moves each ticket to Needs
planning, Later or Todo. Small, clear tasks can go straight to Todo. Move work
from Needs planning to Todo when its plan is agreed and it is ready to start.

Keep issues open through review. When a merge completes the task, close the
issue as completed and set Project Status to Done. Close cancelled or duplicate
issues as not planned, with a reason or a link to the retained issue. Do not
mark them Done.

Priority is a single Project field: Urgent, High, Medium or Low. Leave it empty
when no priority is set. Labels describe the kind of work, such as `bug` or
`enhancement`; do not use labels as a second status or priority system. Use
parent issues and sub-issues for larger features. Keep dependency links
explicit in the description.

## Plans, discussion and pull requests

Keep the problem, desired result, agreed decisions, implementation plan,
verification and dependencies in the issue description. Keep discussion and
implementation results in comments.

Use a GitHub issue reference such as `#123` for current work. Old `MY-...`
references in commits and PRs are Linear tickets, which are retired.

Link a pull request with `Closes #NUMBER` when merging it completes the issue's
scope. Use `Refs #NUMBER` when work remains. Record the PR link, changes, actual
checks and remaining acceptance in an issue comment. Merge only with squash
merge. A merge does not deploy: deploys go through the `deploy-prod` skill.
