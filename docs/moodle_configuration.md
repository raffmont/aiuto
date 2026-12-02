# Moodle configuration for question exchange

AIuto exchanges question-bank items through Moodle’s native Moodle XML format. The Compose stack deploys AIuto, its database and local inference services. The institution operates Moodle separately and authorises staff in each system. File exchange uses each application’s existing accounts and permissions.

## Prepare a destination question bank

1. In a Moodle course where the operator has question-bank import and export permissions, identify the appropriate bank and a destination category. Use a separate category or a test course for initial validation.
2. Open the question-bank import or export function and choose **Moodle XML format**. The location of these controls varies across Moodle versions and themes.
3. For an AIuto export, choose whether to apply category information from the file or import into a selected Moodle category. Review the destination context and match-grade behaviour in the import screen before confirming. [Moodle XML format](https://docs.moodle.org/405/en/Moodle_XML_format)
4. Verify the resulting items in Moodle. Preview representative questions, including multiple-answer fractions and essay grading guidance, before adding them to a quiz.

AIuto requires no Moodle plugin, API token, shared database, or installation-specific connector settings for this workflow. Access to staff exports remains subject to AIuto’s course and role checks. Treat XML files as assessment material because they can contain correct answers and grading guidance.

For a reproducible native-import check, the repository contains `scripts/test-moodle`. It exports the seeded AIuto question bank and imports it into a disposable Moodle 4.5.4 installation. The script uses Docker and a separate temporary database. Consult [TEST_REPORT.md](TEST_REPORT.md) for the observed results and [Moodle exchange](moodle_import_export_synchronization.md) for the transfer procedure.
