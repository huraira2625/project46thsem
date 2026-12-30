import os
from datetime import date
from functools import wraps
import psycopg
from psycopg.rows import dict_row
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

def is_library_staff(user):
    """Only explicitly assigned librarians and superadmins may manage records."""
    return user.is_authenticated and (
        user.is_superuser or user.groups.filter(name__in=("superadmin", "librarian")).exists()
    )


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


@login_required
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
                        "SELECT EXISTS(SELECT 1 FROM transactions WHERE book_id=%s) AS linked",
                        (book_id,),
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
                    if action == "borrow":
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
                                conn.execute("INSERT INTO transactions (book_id,member_id,borrow_date,status) VALUES (%s,%s,%s,%s)", (book_id,member_id,str(date.today()),"Borrowed"))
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
        loans = conn.execute("""SELECT t.id,b.title,m.name,t.borrow_date,t.return_date,t.status
            FROM transactions t JOIN books b ON t.book_id=b.id JOIN members m ON t.member_id=m.id
            ORDER BY t.id DESC""").fetchall()
    return render(request, "transactions.html", {"books": available, "members": member_rows, "transactions": loans})


@login_required
def my_account(request):
    """Show the signed-in user's account details and role-aware shortcuts."""
    user = request.user
    if user.is_superuser:
        role = "Super administrator"
    elif user.groups.filter(name="librarian").exists() or user.is_staff:
        role = "Administrator / librarian"
    else:
        role = "Library member"
    return render(request, "my_account.html", {"account_role": role})
