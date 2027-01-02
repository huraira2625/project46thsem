import os
import hashlib
import secrets
import uuid
import logging
import re
from datetime import date
from django.contrib.auth import get_user_model, login
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from allauth.account.models import EmailAddress
from library_app.models import StaffProfile, StaffInvitation, MemberBorrowingRestriction, LibraryAuditEvent
from library_app.security.nid import encrypt_nid, decrypt_nid
from library_app.audit import record_library_event
from datetime import timedelta
from functools import wraps
import psycopg
from psycopg.rows import dict_row
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods
from django.utils import timezone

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
                        record_library_event(
                            actor=request.user,
                            category="catalogue",
                            action="book_updated",
                            description="A librarian updated a catalogue record.",
                            object_type="book",
                            object_id=book_id,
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
                        record_library_event(
                            actor=request.user,
                            category="catalogue",
                            action="book_deleted",
                            description="A librarian deleted a catalogue record with no borrowing history.",
                            object_type="book",
                            object_id=book_id,
                        )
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
                created_book = conn.execute(
                    "INSERT INTO books (title,author,isbn,total_copies,available_copies) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                    (title,author,isbn,copies,copies),
                ).fetchone()
            record_library_event(
                actor=request.user,
                category="catalogue",
                action="book_created",
                description="A librarian added a book to the catalogue.",
                object_type="book",
                object_id=created_book["id"],
            )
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


@login_required
@require_http_methods(["POST"])
def request_book(request, book_id):
    """Create a pending borrowing request for an eligible, verified member."""
    if is_library_staff(request.user):
        messages.error(request, "Staff accounts cannot submit member borrowing requests.")
        return redirect("books")
    if not EmailAddress.objects.filter(user=request.user, verified=True).exists():
        messages.error(request, "Please verify your email address before requesting a book.")
        return redirect("books")
    if MemberBorrowingRestriction.objects.filter(
        user=request.user, resolved_at__isnull=True
    ).exists():
        messages.error(
            request,
            "Your borrowing is temporarily restricted. Please contact the library about the outstanding loan.",
        )
        return redirect("books")
    try:
        with db() as conn:
            with conn.transaction():
                restricted = conn.execute(
                    """SELECT EXISTS(
                        SELECT 1 FROM library_app_memberborrowingrestriction
                        WHERE user_id=%s AND resolved_at IS NULL
                    ) AS restricted""",
                    (request.user.id,),
                ).fetchone()["restricted"]
                if restricted:
                    messages.error(
                        request,
                        "Your borrowing is temporarily restricted. Please contact the library about the outstanding loan.",
                    )
                    return redirect("books")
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
                        created = conn.execute(
                            "INSERT INTO borrow_requests (user_id, book_id, status) VALUES (%s, %s, 'Pending') RETURNING id",
                            (request.user.id, book_id),
                        ).fetchone()
                        record_library_event(
                            actor=request.user,
                            subject=request.user,
                            category="borrowing",
                            action="request_submitted",
                            description="A member submitted a borrowing request.",
                            object_type="borrow_request",
                            object_id=created["id"],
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
        if action in {"disable_account", "restore_account"}:
            if not is_superadmin(request.user):
                return HttpResponseForbidden("Only the superadmin can change member account access.")
            member_user = get_user_model().objects.filter(pk=request.POST.get("user_id")).first()
            if not member_user or is_library_staff(member_user):
                messages.error(request, "That member account cannot be changed here.")
                return redirect("members")
            if action == "disable_account":
                disable_reason = request.POST.get("reason", "")
                allowed_disable_reasons = {
                    "repeated_overdue": "repeated overdue loans",
                    "policy_violation": "library policy violation",
                    "account_misuse": "misuse of the library account",
                    "other": "other documented reason",
                }
                if disable_reason not in allowed_disable_reasons:
                    messages.error(request, "Choose a valid reason before disabling an account.")
                    return redirect("members")
                if not member_user.is_active:
                    messages.info(request, "This member account is already disabled.")
                else:
                    with transaction.atomic():
                        member_user.is_active = False
                        member_user.save(update_fields=["is_active"])
                        record_library_event(
                            actor=request.user,
                            subject=member_user,
                            category="account_access",
                            action="member_account_disabled",
                            description=f"A superadmin disabled a member account (reason: {allowed_disable_reasons[disable_reason]}).",
                            object_type="user",
                            object_id=member_user.pk,
                        )
                    messages.success(request, "Member account disabled. The member can no longer sign in.")
            else:
                if member_user.is_active:
                    messages.info(request, "This member account is already active.")
                else:
                    with transaction.atomic():
                        member_user.is_active = True
                        member_user.save(update_fields=["is_active"])
                        record_library_event(
                            actor=request.user,
                            subject=member_user,
                            category="account_access",
                            action="member_account_restored",
                            description="A superadmin restored a member account.",
                            object_type="user",
                            object_id=member_user.pk,
                        )
                    messages.success(request, "Member account access restored.")
            return redirect("members")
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
                subject_user = get_user_model().objects.filter(email__iexact=email).first()
                record_library_event(
                    actor=request.user,
                    subject=subject_user,
                    category="member_management",
                    action="member_record_updated",
                    description="A librarian updated a member directory record.",
                    object_type="member",
                    object_id=member_id,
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
                        deleted_member = conn.execute(
                            "SELECT email FROM members WHERE id=%s", (member_id,)
                        ).fetchone()
                        conn.execute("DELETE FROM members WHERE id=%s", (member_id,))
                        subject_user = get_user_model().objects.filter(
                            email__iexact=deleted_member["email"]
                        ).first() if deleted_member else None
                        record_library_event(
                            actor=request.user,
                            subject=subject_user,
                            category="member_management",
                            action="member_record_deleted",
                            description="A librarian deleted an unlinked member directory record.",
                            object_type="member",
                            object_id=member_id,
                        )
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
                subject_user = get_user_model().objects.filter(email__iexact=email).first()
                record_library_event(
                    actor=request.user,
                    subject=subject_user,
                    category="member_management",
                    action="member_record_created",
                    description="A librarian created a member directory record.",
                    object_type="member",
                    object_id=email[:80],
                )
                messages.success(request, "Member registered successfully!")
            except psycopg.IntegrityError:
                messages.error(request, "That email address is already registered.")
            except psycopg.Error:
                messages.error(request, "The member could not be registered. Please try again.")
        return redirect("members")
    with db() as conn:
        rows = conn.execute(
            """SELECT m.*, u.id AS account_user_id, u.is_active AS account_is_active
               FROM members m
               LEFT JOIN auth_user u ON LOWER(u.email)=LOWER(m.email)
               ORDER BY m.id DESC"""
        ).fetchall()
    return render(request, "members.html", {
        "members": rows,
        "fields": [("name", "Full Name", "text"), ("email", "Email Address", "email"), ("phone", "Phone Number", "text")],
    })

@staff_required
@require_http_methods(["GET", "POST"])
def transactions(request):
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "resolve_restriction":
            if not is_superadmin(request.user):
                return HttpResponseForbidden("Only the superadmin can override a borrowing restriction.")
            restriction = MemberBorrowingRestriction.objects.select_related("user").filter(
                pk=request.POST.get("restriction_id"), resolved_at__isnull=True
            ).first()
            resolution_note = request.POST.get("resolution_note", "").strip()
            if not restriction:
                messages.error(request, "That borrowing restriction is no longer active.")
            elif len(resolution_note) < 5 or len(resolution_note) > 500:
                messages.error(request, "Enter a clear reason (5–500 characters) for overriding the restriction.")
            else:
                with transaction.atomic():
                    restriction.resolved_at = timezone.now()
                    restriction.resolved_by = request.user
                    restriction.resolution_note = resolution_note
                    restriction.save(update_fields=["resolved_at", "resolved_by", "resolution_note"])
                    record_library_event(
                        actor=request.user,
                        subject=restriction.user,
                        category="member_restriction",
                        action="borrowing_restriction_overridden",
                        description="A superadmin overrode a borrowing restriction after review.",
                        object_type="borrowing_restriction",
                        object_id=restriction.pk,
                    )
                messages.success(request, "Borrowing restriction removed.")
            return redirect("transactions")
        if action == "flag_overdue":
            transaction_id = request.POST.get("transaction_id")
            with db() as conn:
                overdue = conn.execute(
                    """SELECT t.id, t.due_date, b.title, m.email
                       FROM transactions t
                       JOIN books b ON b.id=t.book_id
                       JOIN members m ON m.id=t.member_id
                       WHERE t.id=%s AND t.status='Borrowed'
                         AND t.due_date < CURRENT_DATE""",
                    (transaction_id,),
                ).fetchone()
            if not overdue:
                messages.error(request, "Only an active overdue loan can be flagged.")
                return redirect("transactions")
            member_user = get_user_model().objects.filter(email__iexact=overdue["email"]).first()
            if not member_user or is_library_staff(member_user):
                messages.error(request, "No eligible member account is linked to this overdue loan.")
                return redirect("transactions")
            if MemberBorrowingRestriction.objects.filter(
                user=member_user, resolved_at__isnull=True
            ).exists():
                messages.info(request, "This member already has an active borrowing restriction.")
                return redirect("transactions")
            with transaction.atomic():
                restriction = MemberBorrowingRestriction.objects.create(
                    user=member_user,
                    transaction_id=int(transaction_id),
                    reason=f"Overdue loan: {overdue['title']}"[:500],
                    staff_note=request.POST.get("staff_note", "").strip()[:2000],
                    created_by=request.user,
                )
                record_library_event(
                    actor=request.user,
                    subject=member_user,
                    category="member_restriction",
                    action="borrowing_restricted",
                    description="A librarian restricted new borrowing requests because of an overdue loan.",
                    object_type="borrowing_restriction",
                    object_id=restriction.pk,
                    metadata={"transaction_id": int(transaction_id)},
                )
            messages.success(request, "The member is now restricted from submitting new borrowing requests.")
            return redirect("transactions")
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
                        elif MemberBorrowingRestriction.objects.filter(
                            user_id=borrowing_request["user_id"], resolved_at__isnull=True
                        ).exists():
                            messages.error(request, "This member has an active borrowing restriction. Resolve it before approving another loan.")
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
                                    subject_user = get_user_model().objects.filter(
                                        pk=borrowing_request["user_id"]
                                    ).first()
                                    record_library_event(
                                        actor=request.user,
                                        subject=subject_user,
                                        category="borrowing",
                                        action="request_approved",
                                        description="A librarian approved a member borrowing request.",
                                        object_type="transaction",
                                        object_id=loan["id"],
                                    )
                                    messages.success(request, f"Request approved. Return due by {due:%B %d, %Y}.")
                    elif action == "reject_request":
                        request_id = request.POST.get("request_id")
                        rejected_request = conn.execute(
                            "SELECT user_id FROM borrow_requests WHERE id=%s AND status='Pending' FOR UPDATE",
                            (request_id,),
                        ).fetchone()
                        updated = conn.execute(
                            """UPDATE borrow_requests
                               SET status='Rejected', reviewed_at=NOW(), reviewed_by=%s
                               WHERE id=%s AND status='Pending' RETURNING id""",
                            (request.user.id, request_id),
                        ).fetchone()
                        if updated:
                            subject_user = get_user_model().objects.filter(
                                pk=rejected_request["user_id"]
                            ).first() if rejected_request else None
                            record_library_event(
                                actor=request.user,
                                subject=subject_user,
                                category="borrowing",
                                action="request_rejected",
                                description="A librarian rejected a member borrowing request.",
                                object_type="borrow_request",
                                object_id=request_id,
                            )
                            messages.success(request, "Borrowing request rejected.")
                        else:
                            messages.error(request, "That request is no longer pending.")
                    elif action == "borrow":
                        book_id, member_id = request.POST.get("book_id"), request.POST.get("member_id")
                        if not book_id or not member_id:
                            messages.error(request, "Please select both a book and a member.")
                        else:
                            book = conn.execute("SELECT available_copies FROM books WHERE id=%s FOR UPDATE", (book_id,)).fetchone()
                            member = conn.execute("SELECT id, email FROM members WHERE id=%s", (member_id,)).fetchone()
                            member_user = get_user_model().objects.filter(
                                email__iexact=member["email"]
                            ).first() if member else None
                            if not book or not member:
                                messages.error(request, "The selected book or member could not be found.")
                            elif member_user and MemberBorrowingRestriction.objects.filter(
                                user=member_user, resolved_at__isnull=True
                            ).exists():
                                messages.error(request, "This member has an active borrowing restriction. Resolve it before issuing another book.")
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
                                subject_user = get_user_model().objects.filter(
                                    email__iexact=member["email"]
                                ).first()
                                record_library_event(
                                    actor=request.user,
                                    subject=subject_user,
                                    category="borrowing",
                                    action="book_checked_out",
                                    description="A librarian checked out a book to a member.",
                                    object_type="book",
                                    object_id=book_id,
                                )
                                messages.success(request, "Book checked out successfully!")
                    elif action == "return":
                        txn_id = request.POST.get("transaction_id")
                        loan = conn.execute(
                            """SELECT t.book_id, m.email FROM transactions t
                               JOIN members m ON m.id=t.member_id
                               WHERE t.id=%s AND t.status='Borrowed' FOR UPDATE OF t""",
                            (txn_id,),
                        ).fetchone()
                        if loan:
                            conn.execute("UPDATE transactions SET status='Returned',return_date=%s WHERE id=%s AND status='Borrowed'", (str(date.today()),txn_id))
                            conn.execute("UPDATE books SET available_copies=available_copies+1 WHERE id=%s", (loan["book_id"],))
                            resolved_count = MemberBorrowingRestriction.objects.filter(
                                transaction_id=txn_id, resolved_at__isnull=True
                            ).update(
                                resolved_at=timezone.now(),
                                resolved_by=request.user,
                                resolution_note="The overdue book was recorded as returned.",
                            )
                            subject_user = get_user_model().objects.filter(
                                email__iexact=loan["email"]
                            ).first()
                            record_library_event(
                                actor=request.user,
                                subject=subject_user,
                                category="borrowing",
                                action="book_returned",
                                description="A librarian recorded a book return.",
                                object_type="transaction",
                                object_id=txn_id,
                            )
                            if resolved_count:
                                record_library_event(
                                    actor=request.user,
                                    subject=subject_user,
                                    category="member_restriction",
                                    action="borrowing_restriction_resolved",
                                    description="An overdue borrowing restriction was resolved after the book was returned.",
                                    object_type="transaction",
                                    object_id=txn_id,
                                )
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
        overdue_loans = conn.execute(
            """SELECT t.id, t.due_date, b.title, m.name, m.email,
                      (CURRENT_DATE - t.due_date) AS days_overdue,
                      u.id AS user_id, r.id AS restriction_id, r.staff_note, r.dispute_note, r.disputed_at
               FROM transactions t
               JOIN books b ON b.id=t.book_id
               JOIN members m ON m.id=t.member_id
               LEFT JOIN auth_user u ON LOWER(u.email)=LOWER(m.email)
               LEFT JOIN library_app_memberborrowingrestriction r
                 ON r.user_id=u.id AND r.resolved_at IS NULL
               WHERE t.status='Borrowed' AND t.due_date < CURRENT_DATE
               ORDER BY t.due_date ASC"""
        ).fetchall()
    return render(request, "transactions.html", {
        "books": available, "members": member_rows, "transactions": loans,
        "pending_requests": pending_requests, "overdue_loans": overdue_loans,
    })


@login_required
def my_account(request):
    """Show account details and this member's borrowing activity."""
    user = request.user
    if request.method == "POST" and request.POST.get("action") == "dispute_restriction":
        if is_library_staff(user):
            return HttpResponseForbidden("Staff accounts cannot dispute member borrowing restrictions.")
        restriction = MemberBorrowingRestriction.objects.filter(
            pk=request.POST.get("restriction_id"),
            user=user,
            resolved_at__isnull=True,
            disputed_at__isnull=True,
        ).first()
        dispute_note = request.POST.get("dispute_note", "").strip()
        if not restriction:
            messages.error(request, "That restriction cannot be disputed again.")
        elif len(dispute_note) < 10 or len(dispute_note) > 1000:
            messages.error(request, "Please explain the issue in 10–1,000 characters.")
        else:
            with transaction.atomic():
                restriction.dispute_note = dispute_note
                restriction.disputed_at = timezone.now()
                restriction.save(update_fields=["dispute_note", "disputed_at"])
                record_library_event(
                    actor=user,
                    subject=user,
                    category="member_restriction",
                    action="restriction_dispute_submitted",
                    description="A member submitted a dispute about a borrowing restriction.",
                    object_type="borrowing_restriction",
                    object_id=restriction.pk,
                )
            messages.success(request, "Your dispute has been sent to the library for review.")
        return redirect("my_account")
    if is_superadmin(user):
        role = "Super administrator"
    elif is_library_staff(user):
        role = "Librarian"
    else:
        role = "Library member"
    borrowing_activity = []
    if role == "Library member":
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
    active_restrictions = []
    if role == "Library member":
        active_restrictions = MemberBorrowingRestriction.objects.filter(
            user=user, resolved_at__isnull=True
        ).order_by("-created_at")
    staff_profile = StaffProfile.objects.filter(user=user).first()
    return render(request, "my_account.html", {
        "account_role": role,
        "borrowing_activity": borrowing_activity,
        "active_restrictions": active_restrictions,
        "staff_profile": staff_profile,
    })



def is_superadmin(user):
    return user.is_authenticated and (
        user.is_superuser or user.groups.filter(name="superadmin").exists()
    )


def superadmin_required(view_func):
    @wraps(view_func)
    @login_required
    def wrapped(request, *args, **kwargs):
        if not is_superadmin(request.user):
            return HttpResponseForbidden("Only the superadmin can manage staff.")
        return view_func(request, *args, **kwargs)
    return wrapped


@superadmin_required
@require_http_methods(["GET", "POST"])
def staff_management(request):
    if request.method == "POST":
        action = request.POST.get("action", "invite")
        if action == "deactivate":
            profile = StaffProfile.objects.select_related("user").filter(pk=request.POST.get("profile_id")).first()
            if not profile or profile.user.is_superuser or profile.user.groups.filter(name="superadmin").exists() or profile.user_id == request.user.id:
                messages.error(request, "That staff account cannot be deactivated from this screen.")
            else:
                profile.user.is_active = False
                profile.user.save(update_fields=["is_active"])
                record_library_event(
                    actor=request.user,
                    subject=profile.user,
                    category="staff_administration",
                    action="staff_deactivated",
                    description="A superadmin deactivated a staff account.",
                    object_type="staff_profile",
                    object_id=profile.pk,
                )
                messages.success(request, f"Access for {profile.full_name} has been deactivated.")
            return redirect("staff_management")
        if action == "revoke":
            invitation_id = request.POST.get("invitation_id")
            updated = StaffInvitation.objects.filter(
                pk=invitation_id, accepted_at__isnull=True, revoked_at__isnull=True
            ).update(revoked_at=timezone.now())
            if updated:
                record_library_event(
                    actor=request.user,
                    category="staff_administration",
                    action="staff_invitation_revoked",
                    description="A superadmin revoked a pending staff invitation.",
                    object_type="staff_invitation",
                    object_id=invitation_id,
                )
            messages.success(request, "Invitation revoked." if updated else "That invitation is no longer active.")
            return redirect("staff_management")

        full_name = request.POST.get("full_name", "").strip()
        email = request.POST.get("email", "").strip().lower()
        phone = request.POST.get("phone", "").strip()
        nid = request.POST.get("nid", "").strip()
        marital_status = request.POST.get("marital_status", "")
        dob_text = request.POST.get("date_of_birth", "")
        valid_statuses = {choice[0] for choice in StaffProfile.MARITAL_STATUS_CHOICES}
        try:
            dob = date.fromisoformat(dob_text)
            if not full_name or len(full_name) > 200 or not phone or len(phone) > 32:
                raise ValueError
            if marital_status not in valid_statuses or not nid:
                raise ValueError
            from django.core.validators import validate_email
            validate_email(email)
            if dob >= timezone.localdate():
                raise ValueError
            if get_user_model().objects.filter(email__iexact=email).exists():
                messages.error(request, "An account already uses that email. Use a different address for this invitation.")
                return redirect("staff_management")
            if StaffInvitation.objects.filter(email__iexact=email, accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=timezone.now()).exists():
                messages.error(request, "There is already an active invitation for that email.")
                return redirect("staff_management")
            encrypted_nid = encrypt_nid(nid)
        except (ValueError, ValidationError, RuntimeError):
            messages.error(request, "Please enter valid staff details and check the encryption-key configuration.")
            return redirect("staff_management")

        public_app_url = os.environ.get("PUBLIC_APP_URL", "").rstrip("/")
        if not public_app_url.startswith("https://"):
            messages.error(request, "Staff invitations are temporarily unavailable because the public application URL is not configured.")
            return redirect("staff_management")

        raw_token = secrets.token_urlsafe(32)
        invitation = StaffInvitation.objects.create(
            email=email, full_name=full_name, date_of_birth=dob, phone=phone,
            national_id_encrypted=encrypted_nid, marital_status=marital_status,
            token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            expires_at=timezone.now() + timedelta(hours=48),
            created_by=request.user,
        )
        accept_url = (
            f"{public_app_url}"
            f"{reverse('staff_invitation_accept', kwargs={'token': raw_token})}"
        )
        try:
            send_mail(
                subject="Invitation to join Gawsia Public Library",
                message=(
                    f"Hello {full_name},\n\nYou have been invited to join Gawsia Public Library as a librarian. "
                    f"Use this secure link to verify your email and set your password:\n{accept_url}\n\n"
                    "This invitation can be used once and expires in 48 hours. If you were not expecting it, ignore this email."
                ),
                from_email=None, recipient_list=[email], fail_silently=False,
            )
        except Exception as exc:
            # Log only SMTP diagnostic metadata. Never log recipients, sender addresses,
            # invitation URLs, message bodies, credentials, or raw exception strings.
            smtp_code = getattr(exc, "smtp_code", None)
            smtp_error = getattr(exc, "smtp_error", b"")
            if isinstance(smtp_error, bytes):
                smtp_error = smtp_error.decode("utf-8", errors="replace")
            safe_response = str(smtp_error)
            safe_response = re.sub(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[redacted-email]", safe_response)
            safe_response = re.sub(r"https?://\S+", "[redacted-url]", safe_response)
            safe_response = re.sub(r"\b[A-Za-z0-9_-]{24,}\b", "[redacted-token]", safe_response)
            safe_response = safe_response[:300]
            logging.getLogger(__name__).error(
                "Staff invitation email failed (%s); SMTP code=%s; response=%s",
                type(exc).__name__, smtp_code, safe_response or "[no SMTP response text]",
            )
            invitation.revoked_at = timezone.now()
            invitation.save(update_fields=["revoked_at"])
            messages.error(request, "The invitation email could not be sent. The invitation has been revoked.")
            return redirect("staff_management")
        record_library_event(
            actor=request.user,
            category="staff_administration",
            action="staff_invitation_sent",
            description="A superadmin sent a staff invitation.",
            object_type="staff_invitation",
            object_id=invitation.pk,
        )
        messages.success(request, f"Invitation sent to {email}. It expires in 48 hours.")
        return redirect("staff_management")

    staff = StaffProfile.objects.select_related("user").all()
    invitations = StaffInvitation.objects.select_related("created_by").all()[:50]
    return render(request, "staff_management.html", {"staff_profiles": staff, "invitations": invitations, "now": timezone.now()})


@require_http_methods(["GET", "POST"])
def staff_invitation_accept(request, token):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    invitation = StaffInvitation.objects.filter(token_hash=token_hash).first()
    if not invitation or invitation.accepted_at or invitation.revoked_at or invitation.expires_at <= timezone.now():
        return render(request, "staff_invitation_invalid.html", status=400)

    if request.method == "POST":
        password = request.POST.get("password", "")
        confirmation = request.POST.get("password_confirm", "")
        if password != confirmation:
            messages.error(request, "The passwords do not match.")
            return render(request, "staff_invitation_accept.html", {"invitation": invitation})
        try:
            validate_password(password)
        except ValidationError as exc:
            for error in exc.messages:
                messages.error(request, error)
            return render(request, "staff_invitation_accept.html", {"invitation": invitation})

        with transaction.atomic():
            invitation = StaffInvitation.objects.select_for_update().filter(token_hash=token_hash).first()
            if not invitation or invitation.accepted_at or invitation.revoked_at or invitation.expires_at <= timezone.now():
                return render(request, "staff_invitation_invalid.html", status=400)
            User = get_user_model()
            if User.objects.filter(email__iexact=invitation.email).exists():
                messages.error(request, "An account already exists for this email. Please contact the library superadmin.")
                return render(request, "staff_invitation_accept.html", {"invitation": invitation})
            user = User.objects.create_user(
                username=uuid.uuid4().hex, email=invitation.email,
                password=password, first_name=invitation.full_name[:150],
                is_active=True, is_staff=False,
            )
            EmailAddress.objects.create(user=user, email=invitation.email, primary=True, verified=True)
            librarian_group, _ = Group.objects.get_or_create(name="librarian")
            user.groups.add(librarian_group)
            StaffProfile.objects.create(
                user=user, full_name=invitation.full_name,
                date_of_birth=invitation.date_of_birth, phone=invitation.phone,
                national_id_encrypted=invitation.national_id_encrypted,
                marital_status=invitation.marital_status,
            )
            invitation.accepted_at = timezone.now()
            invitation.save(update_fields=["accepted_at"])
            record_library_event(
                actor=user,
                subject=user,
                category="staff_administration",
                action="staff_invitation_accepted",
                description="A new librarian accepted a staff invitation and activated their account.",
                object_type="staff_profile",
                object_id=user.staff_profile.pk,
            )
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Your email is verified and your librarian account is active.")
        return redirect("my_account")

    return render(request, "staff_invitation_accept.html", {"invitation": invitation})


@login_required
def staff_profile_detail(request, profile_id):
    profile = StaffProfile.objects.select_related("user").filter(pk=profile_id).first()
    if not profile:
        return render(request, "staff_profile_forbidden.html", status=404)
    if not (request.user.pk == profile.user_id or is_superadmin(request.user)):
        return HttpResponseForbidden("You cannot view another staff member's private information.")
    record_library_event(
        actor=request.user,
        subject=profile.user,
        category="staff_profile_access",
        action="private_staff_profile_viewed",
        description="A staff member or superadmin viewed a private staff profile.",
        object_type="staff_profile",
        object_id=profile.pk,
    )
    return render(request, "staff_profile_detail.html", {
        "profile": profile,
        "national_id": decrypt_nid(profile.national_id_encrypted),
    })

@login_required
def activity_log(request):
    """Role-scoped operational activity: members see themselves, staff see work activity, superadmins see all."""
    events = LibraryAuditEvent.objects.select_related("actor", "subject")
    if is_superadmin(request.user):
        page_title = "Audit & Activity"
    elif is_library_staff(request.user):
        events = events.filter(
            Q(actor=request.user)
            | Q(category__in=("borrowing", "member_restriction"), subject__isnull=False)
        )
        page_title = "Member Activity"
    else:
        events = events.filter(Q(actor=request.user) | Q(subject=request.user))
        page_title = "My Activity"
    return render(request, "activity_log.html", {
        "events": events[:250],
        "page_title": page_title,
        "is_superadmin_view": is_superadmin(request.user),
        "is_staff_view": is_library_staff(request.user),
    })
