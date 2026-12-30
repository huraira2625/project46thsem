from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("library_app", "0001_create_library_roles"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
                ALTER TABLE transactions
                ADD COLUMN IF NOT EXISTS due_date DATE;

                CREATE TABLE IF NOT EXISTS borrow_requests (
                    id BIGSERIAL PRIMARY KEY,
                    user_id BIGINT NOT NULL REFERENCES auth_user(id) ON DELETE CASCADE,
                    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
                    status VARCHAR(20) NOT NULL DEFAULT 'Pending'
                        CHECK (status IN ('Pending', 'Approved', 'Rejected')),
                    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    reviewed_at TIMESTAMPTZ NULL,
                    reviewed_by BIGINT NULL REFERENCES auth_user(id) ON DELETE SET NULL,
                    transaction_id INTEGER NULL REFERENCES transactions(id) ON DELETE SET NULL,
                    CONSTRAINT borrow_requests_transaction_unique UNIQUE (transaction_id)
                );

                CREATE INDEX IF NOT EXISTS borrow_requests_user_recent_idx
                    ON borrow_requests (user_id, requested_at DESC);

                CREATE INDEX IF NOT EXISTS borrow_requests_pending_idx
                    ON borrow_requests (requested_at)
                    WHERE status = 'Pending';

                CREATE UNIQUE INDEX IF NOT EXISTS borrow_requests_one_pending_per_book
                    ON borrow_requests (user_id, book_id)
                    WHERE status = 'Pending';
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
