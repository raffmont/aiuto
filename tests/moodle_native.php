<?php
// Synthetic native import and re-export check for the disposable Moodle instance.
// Expected questions come from the AIuto XML itself, so any exported artifact can be checked.
define('CLI_SCRIPT', true);
require('/var/www/html/config.php');
require_once($CFG->libdir . '/questionlib.php');
require_once($CFG->dirroot . '/question/format/xml/format.php');

function aiuto_text($value) {
    return trim(preg_replace('/\s+/u', ' ', html_entity_decode(strip_tags((string)$value), ENT_QUOTES | ENT_HTML5, 'UTF-8')));
}

function aiuto_questions($xml) {
    $result = [];
    foreach ($xml->question as $node) {
        $type = (string)$node['type'];
        if ($type === 'category') {
            continue;
        }
        $fractions = [];
        foreach ($node->answer as $answer) {
            $fractions[] = round((float)$answer['fraction'], 4);
        }
        sort($fractions);
        $result[] = ['name' => aiuto_text($node->name->text), 'type' => $type,
            'text' => aiuto_text($node->questiontext->text), 'fractions' => $fractions];
    }
    usort($result, fn($a, $b) => [$a['name'], $a['type'], $a['text']] <=> [$b['name'], $b['type'], $b['text']]);
    return $result;
}

$source = simplexml_load_file('/acceptance/aiuto.xml', 'SimpleXMLElement', LIBXML_NONET);
if ($source === false || $source->getName() !== 'quiz') {
    throw new RuntimeException('The AIuto artifact is not a Moodle quiz XML file');
}
$expected = aiuto_questions($source);
$expectedcounts = array_count_values(array_column($expected, 'type'));
ksort($expectedcounts);

\core\session\manager::set_user(get_admin());
$course = get_site();
$context = context_course::instance($course->id);
$PAGE->set_context($context);
$category = question_make_default_categories([$context]);
$format = new qformat_xml();
$format->setCategory($category);
$format->setContexts([$context]);
$format->setCourse($course);
$format->setFilename('/acceptance/aiuto.xml');
$format->setRealfilename('aiuto.xml');
$format->setMatchgrades('error');
$format->setCatfromfile(true);
$format->setContextfromfile(false);
$format->setStoponerror(true);
ob_start();
$imported = $format->importpreprocess() && $format->importprocess() && $format->importpostprocess();
$log = ob_get_clean();
if (!$imported) {
    throw new RuntimeException('Moodle native import failed: ' . aiuto_text($log));
}
$rows = $DB->get_records_sql("SELECT id, qtype FROM {question} WHERE parent = 0 AND qtype <> 'random' ORDER BY id");
$counts = array_count_values(array_map(fn($row) => $row->qtype, $rows));
ksort($counts);
if ($counts !== $expectedcounts) {
    throw new RuntimeException('Imported type counts ' . json_encode($counts) . ' differ from the artifact ' . json_encode($expectedcounts));
}

// Re-export every imported question with Moodle's own XML writer and compare it with the artifact.
$writer = new qformat_xml();
$exported = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<quiz>\n";
foreach ($rows as $row) {
    $exported .= $writer->writequestion(question_bank::load_question_data($row->id));
}
$exported .= "</quiz>\n";
$roundtrip = aiuto_questions(simplexml_load_string($exported, 'SimpleXMLElement', LIBXML_NONET));
$differences = [];
foreach ($expected as $index => $question) {
    $other = $roundtrip[$index] ?? null;
    if ($other === null) {
        $differences[] = ['name' => $question['name'], 'missing' => true];
        continue;
    }
    foreach (['name', 'type', 'text', 'fractions'] as $field) {
        if ($question[$field] !== $other[$field]) {
            $differences[] = ['name' => $question['name'], 'field' => $field];
        }
    }
}
if (count($roundtrip) !== count($expected) || $differences) {
    throw new RuntimeException('Moodle re-export differs from the artifact: ' . json_encode(array_slice($differences, 0, 10)));
}
echo json_encode(['moodle' => $CFG->release, 'native_import' => $counts,
    'questions' => count($expected), 'reexport_matches' => true]) . PHP_EOL;
