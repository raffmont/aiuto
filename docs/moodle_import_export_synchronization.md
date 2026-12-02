# Moodle import, export, and synchronisation

A Moodle XML transfer is a point-in-time exchange of question-bank content. Institutional workflows should identify which system supplies the authoritative version of each item and who verifies the destination after transfer.

## Import Moodle questions into AIuto

Export the desired category from Moodle as Moodle XML. In the corresponding AIuto course, open **Sources**, set the question language to English or Italian, and upload the XML file. AIuto creates drafts for supported records and reports unsupported or invalid records separately. It records the filename, an SHA-256 digest, and import results. Review the drafts and flags in AIuto before approving and publishing any item.

| Moodle XML question | AIuto result |
| --- | --- |
| `multichoice` | Single-answer or multiple-answer question according to the file’s `single` flag |
| `truefalse` | True/false question |
| `essay` | Essay with grader guidance where provided |
| Other question types | Flagged for review |

Category labels, supported question text, choice fractions and feedback can be carried across. The importer converts supported HTML to plain text. Rich media and attachments require manual handling. AIuto authorises file uploads at the course level and applies the 50 MiB upload cap.

## Export AIuto publications to Moodle

Download the Moodle XML export from AIuto’s **Question bank** and import it into the intended Moodle question bank. The export contains active publications, including oral items represented as essays. The Moodle essay includes the AIuto model answer as grader guidance. Course enrolments, student practice records, oral interaction, and AIuto’s review history remain in AIuto. [Moodle XML format](https://docs.moodle.org/405/en/Moodle_XML_format)

## Reconcile a subsequent transfer

Synchronisation is a manual procedure. The application does not maintain a cross-system question ID, reconcile changes, run scheduled transfers, or propagate retirements to Moodle. Importing the same XML again can create additional AIuto drafts. When exchanging an updated bank, use a staging category, inspect for duplicates, compare representative marking behaviour, and deliberately update the bank or quiz that students will use. A retirement in AIuto excludes the item from later exports and leaves earlier practice selections intact. Remove or retire its Moodle counterpart separately under local policy.
