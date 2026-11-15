CREATE OR REPLACE FUNCTION assert_new_journal_balances() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (SELECT count(*) FROM postings WHERE journal_id=NEW.id)<2 OR (SELECT COALESCE(sum(credits),0) FROM postings WHERE journal_id=NEW.id)<>0 THEN
  RAISE EXCEPTION 'Empty or unbalanced credit journal';
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER new_balanced_journal AFTER INSERT ON journals DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION assert_new_journal_balances();
