from django.middleware.gzip import GZipMiddleware
from django.utils.cache import patch_vary_headers
from django.utils.http import parse_header_parameters


class NegotiatedGZipMiddleware(GZipMiddleware):
    def process_response(self, request, response):
        # Django's gzip token check ignores an explicit quality of zero.
        for value in request.headers.get("Accept-Encoding", "").split(","):
            coding, parameters = parse_header_parameters(value)
            if coding.lower() == "gzip" and parameters.get("q") in {"0", "0.", "0.0", "0.00", "0.000"}:
                if (response.streaming or len(response.content) >= 200) and "Content-Encoding" not in response:
                    patch_vary_headers(response, ("Accept-Encoding",))
                return response
        return super().process_response(request, response)
