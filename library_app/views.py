import os
from datetime import timedelta
from functools import wraps
import psycopg
from psycopg.rows import dict_row
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from allauth.account.decorators import verified_email_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from .permissions import is_library_staff, is_superadmin, library_role_label

def staff_required(view_func):
    @wraps(view_func)
    @login_required
    def wrapped(request, *args, **kwargs):
        if not is_library_staff(request.user):
            return HttpResponseForbidden("You do not have permission to access this page.")
        return view_func(request, *args, **kwargs)
    return wrapped


def db():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL environment variable is not set.")
    return psycopg.connect(url, row_factory=dict_row)

def home(request):
    """Public library homepage: browse the collection without signing in."""
    query = request.GET.get("q", "").strip()
    with db() as conn:
        if query:
            rows = conn.execute(
                """SELECT id,title,author,isbn,total_copies,available_copies
                   FROM books WHERE title ILIKE %s OR author ILIKE %s OR isbn ILIKE %s
                   ORDER BY title LIMIT 60""",
                (f"%{query}%", f"%{query}%", f"%{query}%"),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT id,title,author,isbn,total_copies,available_copies
                   FROM books ORDER BY title LIMIT 12"""
            ).fetchall()
        totals = conn.execute(
            "SELECT COUNT(*) AS titles, COALESCE(SUM(available_copies),0) AS available FROM books"
        ).fetchone()
    return render(request, "home.html", {"books": rows, "query": query, "totals": totals})


def superadmin_required(view_func):
    """Restrict management of staff accounts to library superadmins only."""
    @wraps(view_func)
    @login_required
    def wrapped(request, *args, **kwargs):
        if not is_superadmin(request.user):
            return HttpResponseForbidden("Only a superadministrator can manage library staff.")
        return view_func(request, *args, **kwargs)
    return wrapped


@superadmin_required
def staff_management(request):
    """Display librarian accounts without exposing private employment data."""
    User = get_user_model()
    librarians = User.objects.filter(
        groups__name="librarian"
    ).distinct().order_by("first_name", "email")
    return render(request, "staff_management.html", {"librarians": librarians})


@staff_required
def dashboard(request):
    with db() as conn:
        books_count = conn.execute("SELECT COUNT(*) AS n FROM books").fetchone()["n"]
        members_count = conn.execute("SELECT COUNT(*) AS n FROM members").fetchone()["n"]
        loans_count = conn.execute("SELECT COUNT(*) AS n FROM transactions WHERE status='Borrowed'").fetchone()["n"]
    cards = [
        ("Book Catalog", books_count, "/books/"),
        ("Library Members", members_count, "/members/"),
        ("Active Loans", loans_count, "/transactions/"),
    ]
    return render(request, "dashboard.html", {"cards": cards})

@require_http_methods(["GET", "POST"])
def books(request):
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect("/accounts/login/?next=/books/")
        if not is_library_staff(request.user):
            return HttpResponseForbidden("Only librarians can modify the catalogue.")
        if request.POST.get("action") == "update":
            book_id = request.POST.get("book_id")
            title = request.POST.get("title", "").strip()
            author = request.POST.get("author", "").strip()
            isbn = request.POST.get("isbn", "").strip()
            try:
                copies = int(request.POST.get("copies", ""))
                if not title or not author or not isbn or copies < 1:
                    raise ValueError
                with db() as conn:
                    active = conn.execute(
                        "SELECT COUNT(*) AS n FROM transactions WHERE book_id=%s AND status='Borrowed'",
                        (book_id,),
                    ).fetchone()["n"]
                    if copies < active:
                        messages.error(request, f"Total copies cannot be less than the {active} copies currently borrowed.")
                    else:
                        conn.execute(
                            """UPDATE books SET title=%s, author=%s, isbn=%s,
                               total_copies=%s, available_copies=%s WHERE id=%s""",
                            (title, author, isbn, copies, copies - active, book_id),
                        )
                        messages.success(request, "Book details updated successfully.")
            except ValueError:
                messages.error(request, "Enter valid book details and at least 1 total copy.")
            except psycopg.IntegrityError:
                messages.error(request, "That ISBN is already used by another book.")
            except psycopg.Error:
                messages.error(request, "The book could not be updated. Please try again.")
            return redirect("books")
        if request.POST.get("action") == "delete":
            book_id = request.POST.get("book_id")
            try:
                with db() as conn:
                    linked = conn.execute(
                        """SELECT (
                            EXISTS(SELECT 1 FROM transactions WHERE book_id=%s)
                            OR EXISTS(SELECT 1 FROM borrow_requests WHERE book_id=%s)
                        ) AS linked""",
                        (book_id, book_id),
                    ).fetchone()["linked"]
                    if linked:
                        messages.error(request, "This book has transaction history and cannot be deleted.")
                    else:
                        conn.execute("DELETE FROM books WHERE id=%s", (book_id,))
                        messages.success(request, "Book deleted successfully.")
            except psycopg.Error:
                messages.error(request, "The book could not be deleted. Please try again.")
            return redirect("books")
        title, author = request.POST.get("title", "").strip(), request.POST.get("author", "").strip()
        isbn, copies_text = request.POST.get("isbn", "").strip(), request.POST.get("copies", "1")
        try:
            copies = int(copies_text)
            if not title or not author or not isbn or copies < 1:
                raise ValueError
            with db() as conn:
                conn.execute("INSERT INTO books (title,author,isbn,total_copies,available_copies) VALUES (%s,%s,%s,%s,%s)", (title,author,isbn,copies,copies))
            messages.success(request, "Book added to catalog successfully!")
        except ValueError:
            messages.error(request, "Enter all book details and a copy count of at least 1.")
        except psycopg.IntegrityError:
            messages.error(request, "That ISBN already exists in the catalog.")
        return redirect("books")
    with db() as conn:
        rows = conn.execute("SELECT * FROM books ORDER BY id DESC").fetchall()
    return render(request, "books.html", {
        "books": rows,
        "can_manage": is_library_staff(request.user),
        "fields": [("title","Book Title","text"),("author","Author Name","text"),("isbn","ISBN Number","text"),("copies","Number of Copies","number")],
        "headers": ["Title","Author","ISBN","Total Copies","Availability"],
    })


@verified_email_required
@require_http_methods(["POST"])
def request_book(request, book_id):
    """Create a pending borrowing request for the signed-in member."""
    try:
        with db() as conn:
            with conn.transaction():
                book = conn.execute(
                    "SELECT id, title, available_copies FROM books WHERE id=%s FOR UPDATE",
                    (book_id,),
                ).fetchone()
                if not book:
                    messages.error(request, "That book could not be found.")
                elif book["available_copies"] < 1:
                    messages.error(request, "This book is currently unavailable.")
                else:
                    duplicate = conn.execute(
                        """SELECT EXISTS(
                            SELECT 1 FROM borrow_requests br
                            LEFT JOIN transactions t ON t.id=br.transaction_id
                            WHERE br.user_id=%s AND br.book_id=%s
                              AND (br.status='Pending' OR (br.status='Approved' AND t.status='Borrowed'))
                        ) AS already_requested""",
                        (request.user.id, book_id),
                    ).fetchone()["already_requested"]
                    if duplicate:
                        messages.info(request, "You already have a pending request or active loan for this book.")
                    else:
                        conn.execute(
                            "INSERT INTO borrow_requests (user_id, book_id, status) VALUES (%s, %s, 'Pending')",
                            (request.user.id, book_id),
                        )
                        messages.success(request, "Your borrowing request has been sent to the library.")
    except psycopg.Error:
        messages.error(request, "We could not submit your request. Please try again.")
    return redirect("books")

@staff_required
@require_http_methods(["GET", "POST"])
def members(request):
    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "update":
            member_id = request.POST.get("member_id")
            name = request.POST.get("name", "").strip()
            email = request.POST.get("email", "").strip().lower()
            phone = request.POST.get("phone", "").strip()
            kind = request.POST.get("membership_type", "Student")
            if not name or not email or not phone or kind not in {"Student", "Faculty", "Researcher"}:
                messages.error(request, "Enter valid details for every member field.")
                return redirect("members")
            try:
                with db() as conn:
                    conn.execute(
                        """UPDATE members SET name=%s, email=%s, phone=%s,
                           membership_type=%s WHERE id=%s""",
                        (name, email, phone, kind, member_id),
                    )
                messages.success(request, "Member details updated successfully.")
            except psycopg.IntegrityError:
                messages.error(request, "That email address is already registered to another member.")
            except psycopg.Error:
                messages.error(request, "The member could not be updated. Please try again.")
            return redirect("members")
        if action == "delete":
            member_id = request.POST.get("member_id")
            try:
                with db() as conn:
                    linked = conn.execute(
                        "SELECT EXISTS(SELECT 1 FROM transactions WHERE member_id=%s) AS linked",
                        (member_id,),
                    ).fetchone()["linked"]
                    if linked:
                        messages.error(request, "This member has transaction history and cannot be deleted.")
                    else:
                        conn.execute("DELETE FROM members WHERE id=%s", (member_id,))
                        messages.success(request, "Member deleted successfully.")
            except psycopg.Error:
                messages.error(request, "The member could not be deleted. Please try again.")
            return redirect("members")

        name = request.POST.get("name", "").strip()
        email = request.POST.get("email", "").strip().lower()
        phone = request.POST.get("phone", "").strip()
        kind = request.POST.get("membership_type", "Student")
        if not name or not email or not phone or kind not in {"Student", "Faculty", "Researcher"}:
            messages.error(request, "All member fields are required.")
        else:
            try:
                with db() as conn:
                    conn.execute(
                        "INSERT INTO members (name,email,phone,membership_type) VALUES (%s,%s,%s,%s)",
                        (name, email, phone, kind),
                    )
                messages.success(request, "Member registered successfully!")
            except psycopg.IntegrityError:
                messages.error(request, "That email address is already registered.")
            except psycopg.Error:
                messages.error(request, "The member could not be registered. Please try again.")
        return redirect("members")
    with db() as conn:
        rows = conn.execute("SELECT * FROM members ORDER BY id DESC").fetchall()
    return render(request, "members.html", {
        "members": rows,
        "fields": [("name", "Full Name", "text"), ("email", "Email Address", "email"), ("phone", "Phone Number", "text")],
    })

@staff_required
@require_http_methods(["GET", "POST"])
def transactions(request):
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            with db() as conn:
                with conn.transaction():
                    if action == "approve_request":
                        request_id = request.POST.get("request_id")
                        borrowing_request = conn.execute(
                            """SELECT id, user_id, book_id FROM borrow_requests
                               WHERE id=%s AND status='Pending' FOR UPDATE""",
                            (request_id,),
                        ).fetchone()
                        if not borrowing_request:
                            messages.error(request, "That request is no longer pending.")
                        else:
                            book = conn.execute(
                                "SELECT id, available_copies FROM books WHERE id=%s FOR UPDATE",
                                (borrowing_request["book_id"],),
                            ).fetchone()
                            if not book or book["available_copies"] < 1:
                                messages.error(request, "No copies are currently available. The request remains pending.")
                            else:
                                borrower = conn.execute(
                                    "SELECT email, first_name, last_name FROM auth_user WHERE id=%s",
                                    (borrowing_request["user_id"],),
                                ).fetchone()
                                if not borrower:
                                    messages.error(request, "The member account could not be found.")
                                else:
                                    member_name = " ".join(
                                        part for part in (borrower["first_name"], borrower["last_name"]) if part
                                    ) or borrower["email"].split("@")[0]
                                    conn.execute(
                                        """INSERT INTO members (name, email, phone, membership_type)
                                           VALUES (%s, %s, %s, %s)
                                           ON CONFLICT (email) DO NOTHING""",
                                        (member_name, borrower["email"], "", "Student"),
                                    )
                                    member = conn.execute(
                                        "SELECT id FROM members WHERE email=%s",
                                        (borrower["email"],),
                                    ).fetchone()
                                    today = timezone.localdate()
                                    due = today + timedelta(days=14)
                                    loan = conn.execute(
                                        """INSERT INTO transactions
                                           (book_id, member_id, borrow_date, due_date, status)
                                           VALUES (%s, %s, %s, %s, 'Borrowed') RETURNING id""",
                                        (book["id"], member["id"], today.isoformat(), due),
                                    ).fetchone()
                                    conn.execute(
                                        "UPDATE books SET available_copies=available_copies-1 WHERE id=%s",
                                        (book["id"],),
                                    )
                                    conn.execute(
                                        """UPDATE borrow_requests
                                           SET status='Approved', reviewed_at=NOW(),
                                               reviewed_by=%s, transaction_id=%s
                                           WHERE id=%s""",
                                        (request.user.id, loan["id"], request_id),
                                    )
                                    messages.success(request, f"Request approved. Return due by {due:%B %d, %Y}.")
                    elif action == "reject_request":
                        request_id = request.POST.get("request_id")
                        updated = conn.execute(
                            """UPDATE borrow_requests
                               SET status='Rejected', reviewed_at=NOW(), reviewed_by=%s
                               WHERE id=%s AND status='Pending' RETURNING id""",
                            (request.user.id, request_id),
                        ).fetchone()
                        if updated:
                            messages.success(request, "Borrowing request rejected.")
                        else:
                            messages.error(request, "That request is no longer pending.")
                    elif action == "borrow":
                        book_id, member_id = request.POST.get("book_id"), request.POST.get("member_id")
                        if not book_id or not member_id:
                            messages.error(request, "Please select both a book and a member.")
                        else:
                            book = conn.execute("SELECT available_copies FROM books WHERE id=%s FOR UPDATE", (book_id,)).fetchone()
                            member = conn.execute("SELECT id FROM members WHERE id=%s", (member_id,)).fetchone()
                            if not book or not member:
                                messages.error(request, "The selected book or member could not be found.")
                            elif book["available_copies"] < 1:
                                messages.error(request, "That book is currently out of stock.")
                            else:
                                conn.execute("UPDATE books SET available_copies=available_copies-1 WHERE id=%s AND available_copies>0", (book_id,))
                                today = timezone.localdate()
                                due = today + timedelta(days=14)
                                conn.execute(
                                    """INSERT INTO transactions
                                       (book_id, member_id, borrow_date, due_date, status)
                                       VALUES (%s, %s, %s, %s, 'Borrowed')""",
                                    (book_id, member_id, today.isoformat(), due),
                                )
                                messages.success(request, "Book checked out successfully!")
                    elif action == "return":
                        txn_id = request.POST.get("transaction_id")
                        loan = conn.execute("SELECT book_id FROM transactions WHERE id=%s AND status='Borrowed' FOR UPDATE", (txn_id,)).fetchone()
                        if loan:
                            conn.execute("UPDATE transactions SET status='Returned',return_date=%s WHERE id=%s AND status='Borrowed'", (str(date.today()),txn_id))
                            conn.execute("UPDATE books SET available_copies=available_copies+1 WHERE id=%s", (loan["book_id"],))
                            messages.success(request, "Book returned successfully!")
                    else:
                        messages.error(request, "Unknown transaction action.")
        except psycopg.Error:
            messages.error(request, "The transaction could not be completed. Please try again.")
        return redirect("transactions")
    with db() as conn:
        available = conn.execute("SELECT id,title,available_copies FROM books WHERE available_copies>0 ORDER BY title").fetchall()
        member_rows = conn.execute("SELECT id,name,email FROM members ORDER BY name").fetchall()
        loans = conn.execute("""SELECT t.id,b.title,m.name,t.borrow_date,t.due_date,t.return_date,t.status
            FROM transactions t JOIN books b ON t.book_id=b.id JOIN members m ON t.member_id=m.id
            ORDER BY t.id DESC""").fetchall()
        pending_requests = conn.execute(
            """SELECT br.id, br.requested_at, b.title, u.email,
                      COALESCE(NULLIF(TRIM(u.first_name || ' ' || u.last_name), ''), u.email) AS member_name
               FROM borrow_requests br
               JOIN books b ON b.id=br.book_id
               JOIN auth_user u ON u.id=br.user_id
               WHERE br.status='Pending'
               ORDER BY br.requested_at ASC"""
        ).fetchall()
    return render(request, "transactions.html", {
        "books": available, "members": member_rows, "transactions": loans,
        "pending_requests": pending_requests,
    })


@login_required
def my_account(request):
    """Show account details and this member's borrowing activity."""
    user = request.user
    role = library_role_label(user)
    with db() as conn:
        borrowing_activity = conn.execute(
            """SELECT br.id, br.status AS request_status, br.requested_at,
                      b.title, t.borrow_date, t.due_date, t.return_date,
                      t.status AS loan_status
               FROM borrow_requests br
               JOIN books b ON b.id=br.book_id
               LEFT JOIN transactions t ON t.id=br.transaction_id
               WHERE br.user_id=%s
               ORDER BY br.requested_at DESC""",
            (user.id,),
        ).fetchall()
    return render(request, "my_account.html", {
        "account_role": role,
        "borrowing_activity": borrowing_activity,
    })
