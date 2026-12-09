"""Test registrations (the form's test mode) may be deleted for good; nothing else may.

Students, their emails and edit history are never hard-deleted (see core 0002 / registration 0002).
The one exception is a student with is_test = true, and the rows that belong to that student, so
Dashboard -> Registration window -> Test registrations can clear them. The triggers are replaced with
versions that refuse exactly as before except for those rows."""
from django.db import migrations

FUNCTIONS = """
CREATE OR REPLACE FUNCTION ws_forbid_delete_unless_test() RETURNS trigger AS $$
BEGIN
  IF TG_TABLE_NAME = 'students' THEN
    IF OLD.is_test THEN RETURN OLD; END IF;
  ELSIF EXISTS (SELECT 1 FROM students s WHERE s.id = OLD.student_id AND s.is_test) THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION 'Hard delete is disabled on table %. Use soft delete (is_deleted = true).', TG_TABLE_NAME
    USING ERRCODE = 'restrict_violation';
END; $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ws_append_only_unless_test() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' AND EXISTS (SELECT 1 FROM students s WHERE s.id = OLD.student_id AND s.is_test) THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION 'Table % is append-only (% not allowed).', TG_TABLE_NAME, TG_OP
    USING ERRCODE = 'restrict_violation';
END; $$ LANGUAGE plpgsql;
"""

FORWARD = FUNCTIONS + """
DROP TRIGGER IF EXISTS students_no_delete ON students;
CREATE TRIGGER students_no_delete BEFORE DELETE ON students
  FOR EACH ROW EXECUTE FUNCTION ws_forbid_delete_unless_test();
DROP TRIGGER IF EXISTS notification_logs_no_delete ON notification_logs;
CREATE TRIGGER notification_logs_no_delete BEFORE DELETE ON notification_logs
  FOR EACH ROW EXECUTE FUNCTION ws_forbid_delete_unless_test();
DROP TRIGGER IF EXISTS edit_history_append_only ON edit_history;
CREATE TRIGGER edit_history_append_only BEFORE UPDATE OR DELETE ON edit_history
  FOR EACH ROW EXECUTE FUNCTION ws_append_only_unless_test();
"""

REVERSE = """
DROP TRIGGER IF EXISTS students_no_delete ON students;
CREATE TRIGGER students_no_delete BEFORE DELETE ON students FOR EACH ROW EXECUTE FUNCTION ws_forbid_delete();
DROP TRIGGER IF EXISTS notification_logs_no_delete ON notification_logs;
CREATE TRIGGER notification_logs_no_delete BEFORE DELETE ON notification_logs
  FOR EACH ROW EXECUTE FUNCTION ws_forbid_delete();
DROP TRIGGER IF EXISTS edit_history_append_only ON edit_history;
CREATE TRIGGER edit_history_append_only BEFORE UPDATE OR DELETE ON edit_history
  FOR EACH ROW EXECUTE FUNCTION ws_append_only();
DROP FUNCTION IF EXISTS ws_forbid_delete_unless_test();
DROP FUNCTION IF EXISTS ws_append_only_unless_test();
"""


class Migration(migrations.Migration):
    dependencies = [("registration", "0015_registration_window"), ("notifications", "0014_inbox_full_settings")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
