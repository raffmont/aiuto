<?php
// Synthetic native import check for the disposable Moodle instance.
define('CLI_SCRIPT', true);
require('/var/www/html/config.php');
require_once($CFG->libdir . '/questionlib.php');
require_once($CFG->dirroot . '/question/format/xml/format.php');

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
if (!$format->importpreprocess() || !$format->importprocess() || !$format->importpostprocess()) {
    throw new RuntimeException('Moodle native import failed');
}
$rows = $DB->get_records_sql('SELECT qtype, COUNT(*) AS questions FROM {question} GROUP BY qtype ORDER BY qtype');
$counts = array_map(fn($row) => (int)$row->questions, $rows);
if ($counts !== ['essay' => 6, 'multichoice' => 4, 'truefalse' => 2]) {
    throw new RuntimeException('Unexpected imported type counts: ' . json_encode($counts));
}
echo json_encode(['data' => 'synthetic', 'moodle' => $CFG->release, 'native_import' => $counts]) . PHP_EOL;
