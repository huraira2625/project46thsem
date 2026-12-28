import os
from datetime import date
import psycopg
from psycopg.rows import dict_row
from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

def db():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL environment variable is not set.")
    return psycopg.connect(url, row_factory=dict_row)

def dashboard(request):
    with db() as conn:
        counts = {
            "books": conn.execute("SELECT COUNT(*) AS n FROM books").fetchone()["n"],
            "members": conn.execute("SELECT COUNT(*) AS n FROM members").fetchone()["n"],
            "loans": conn.execute("SELECT COUNT(*) AS n FROM transactions WHERE status='Borrowed'").fetchone()["n"],
        }
    return render(request, "dashboard.html", {"counts": counts})

@require_http_methods(["GET", "POST"])
def books(request):
    if request.method == "POST":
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
    return render(request, "books.html", {"books": rows})

@require_http_methods(["GET", "POST"])
def members(request):
    if request.method == "POST":
        name, email = request.POST.get("name", "").strip(), request.POST.get("email", "").strip().lower()
        phone, kind = request.POST.get("phone", "").strip(), request.POST.get("membership_type", "Student")
        if not name or not email or not phone:
            messages.error(request, "All member fields are required.")
        else:
            try:
                with db() as conn:
                    conn.execute("INSERT INTO members (name,email,phone,membership_type) VALUES (%s,%s,%s,%s)", (name,email,phone,kind))
                messages.success(request, "Member registered successfully!")
            except psycopg.IntegrityError:
                messages.error(request, "That email address is already registered.")
        return redirect("members")
    with db() as conn:
        rows = conn.execute("SELECT * FROM members ORDER BY id DESC").fetchall()
    return render(request, "members.html", {"members": rows})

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
