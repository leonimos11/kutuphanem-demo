from datetime import timedelta
from ipaddress import ip_address

from django import forms
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.http import require_POST

from .models import LoginThrottle


class LoginForm(forms.Form):
    username = forms.CharField(label="Kullanıcı adı", max_length=150,
                               widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}))
    password = forms.CharField(label="Parola", max_length=512, strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


def _throttle(request):
    raw = request.META.get("HTTP_X_FORWARDED_FOR") if request.is_secure() else None
    try:
        address = str(ip_address(raw or request.META.get("REMOTE_ADDR", "")))
    except ValueError:
        address = "unknown"
    now = timezone.now()
    device = salted_hmac("library-login", address).hexdigest()
    with transaction.atomic():
        LoginThrottle.objects.filter(window_until__lte=now).delete()
        rows = [
            (LoginThrottle.objects.get_or_create(key=device, defaults={"window_until": now + timedelta(minutes=10)})[0], 7),
            (LoginThrottle.objects.get_or_create(key="global", defaults={"window_until": now + timedelta(minutes=10)})[0], 35),
        ]
        if any(row.failures >= limit for row, limit in rows):
            return False
        for row, _ in rows:
            row.failures += 1
            row.save(update_fields=["failures"])
    return True


@login_not_required
def sign_in(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if settings.LOCAL_BROWSER and not get_user_model().objects.filter(is_superuser=True).exists():
        return redirect("setup")
    form = LoginForm(request.POST if request.method == "POST" else None)
    status = 200
    if request.method == "POST" and form.is_valid():
        if not _throttle(request):
            form.add_error(None, "Çok fazla giriş denemesi. Birkaç dakika sonra tekrar deneyin.")
            status = 429
        else:
            user = authenticate(request, **form.cleaned_data)
            if user is not None and user.is_superuser:
                login(request, user)
                return redirect("dashboard")
            form.add_error(None, "Kullanıcı adı veya parola hatalı.")
    return render(request, "login.html", {"form": form}, status=status)


@require_POST
def sign_out(request):
    logout(request)
    return redirect("login")


def csrf_failure(request, reason=""):
    return render(request, "error.html", {
        "title": "İstek doğrulanamadı",
        "detail": "Sayfayı yeniden yükleyip işlemi tekrar deneyin.",
    }, status=403)


class SetupForm(forms.Form):
    username = forms.CharField(label="Kullanıcı adı", max_length=150,
                               widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}))
    password = forms.CharField(label="Parola", strip=False, min_length=12, max_length=512,
                               widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    repeated = forms.CharField(label="Parolayı tekrar yazın", strip=False, max_length=512,
                               widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean(self):
        data = super().clean()
        if password := data.get("password"):
            if data.get("repeated") != password:
                self.add_error("repeated", "Parolalar eşleşmedi.")
            try:
                validate_password(password, get_user_model()(username=data.get("username", "")))
            except forms.ValidationError as exc:
                self.add_error("password", exc)
        return data


@login_not_required
def setup(request):
    if not settings.LOCAL_BROWSER or request.META.get("REMOTE_ADDR") != "127.0.0.1":
        raise Http404
    users = get_user_model().objects
    if users.filter(is_superuser=True).exists():
        return redirect("login")
    form = SetupForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = users.model(username=form.cleaned_data["username"], is_staff=True, is_superuser=True)
        user.set_password(form.cleaned_data["password"])
        with transaction.atomic():
            if users.filter(is_superuser=True).exists():
                return redirect("login")
            user.save()
        login(request, user)
        return redirect("dashboard")
    return render(request, "setup.html", {"form": form})


@login_not_required
def browser_lease(request):
    on_mac = request.META.get("REMOTE_ADDR") == "127.0.0.1"
    on_phone = request.META.get("LIBRARY_PHONE") == "1"
    if not settings.LOCAL_BROWSER or not (on_mac or on_phone):
        raise Http404
    return HttpResponse(status=204)
