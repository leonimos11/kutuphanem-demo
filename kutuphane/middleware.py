class ResponseHeaders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
            "style-src 'self'; img-src 'self' blob:; media-src 'self' blob:; "
            "worker-src 'self'; connect-src 'self'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        response.headers.setdefault("Cache-Control", "no-store")
        if request.META.get("LIBRARY_PHONE") == "1":
            response.headers["Strict-Transport-Security"] = "max-age=86400"
            for cookie in response.cookies.values():
                cookie["secure"] = True
        return response


class MaintenanceGate:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings
        from django.http import HttpResponse
        from django.urls import Resolver404, resolve
        from operations.storage import BusyError, file_lock

        if not settings.DATA_HOME.exists():
            return self.get_response(request)
        try:
            match = resolve(request.path_info)
        except Resolver404:
            match = None
        restore = match and match.url_name == "backup_restore" and request.method == "POST"
        lease = file_lock("maintenance", exclusive=bool(restore), blocking=False)
        try:
            lease.__enter__()
        except BusyError:
            return HttpResponse("Kütüphane bakımda. Biraz sonra tekrar deneyin.", status=503,
                                headers={"Retry-After": "5"}, content_type="text/plain; charset=utf-8")
        try:
            response = self.get_response(request)
        except BaseException:
            lease.__exit__(None, None, None)
            raise
        if response.streaming:
            # The lease must also cover database iteration during a streamed export.
            response._resource_closers.append(lambda: lease.__exit__(None, None, None))
        else:
            lease.__exit__(None, None, None)
        return response
