from django.db import migrations


CREATE = [
    "CREATE VIRTUAL TABLE catalog_book_fts USING fts5(search_index, tokenize='trigram')",
    "INSERT INTO catalog_book_fts(rowid, search_index) SELECT id, search_index FROM catalog_book",
    """CREATE TRIGGER catalog_book_fts_insert AFTER INSERT ON catalog_book BEGIN
         INSERT INTO catalog_book_fts(rowid, search_index) VALUES (NEW.id, NEW.search_index);
       END""",
    """CREATE TRIGGER catalog_book_fts_update AFTER UPDATE OF search_index ON catalog_book BEGIN
         UPDATE catalog_book_fts SET search_index=NEW.search_index WHERE rowid=OLD.id;
       END""",
    """CREATE TRIGGER catalog_book_fts_delete AFTER DELETE ON catalog_book BEGIN
         DELETE FROM catalog_book_fts WHERE rowid=OLD.id;
       END""",
]
DROP = [
    "DROP TRIGGER catalog_book_fts_delete",
    "DROP TRIGGER catalog_book_fts_update",
    "DROP TRIGGER catalog_book_fts_insert",
    "DROP TABLE catalog_book_fts",
]


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]
    operations = [migrations.RunSQL(CREATE, reverse_sql=DROP)]
