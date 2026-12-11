// SPDX-License-Identifier: CPAL-1.0
#include <curl/curl.h>
#include <string.h>

struct result {
    long status, version, connections;
    curl_off_t connect, crypto, first, total, pretransfer;
};

CURL *bench_new(void) { return curl_easy_init(); }
void bench_free(CURL *curl) { curl_easy_cleanup(curl); }

int bench_request(CURL *curl, const char *url, int h3, int fresh, const char *ca,
                  const char *body, long size, const char *header,
                  curl_write_callback write, curl_write_callback headers,
                  long timeout, struct result *result) {
    struct curl_slist *fields = NULL;
    if (header && !(fields = curl_slist_append(NULL, header))) return CURLE_OUT_OF_MEMORY;
    memset(result, 0, sizeof(*result));
    curl_easy_reset(curl);
    curl_easy_setopt(curl, CURLOPT_URL, url);
    curl_easy_setopt(curl, CURLOPT_PROXY, "");
    curl_easy_setopt(curl, CURLOPT_HTTP_VERSION, h3 ? CURL_HTTP_VERSION_3ONLY : CURL_HTTP_VERSION_1_1);
    curl_easy_setopt(curl, CURLOPT_CAINFO, ca);
    curl_easy_setopt(curl, CURLOPT_SSLVERSION, CURL_SSLVERSION_TLSv1_3);
    curl_easy_setopt(curl, CURLOPT_SSL_SESSIONID_CACHE, 0L);
    curl_easy_setopt(curl, CURLOPT_FRESH_CONNECT, (long) fresh);
    curl_easy_setopt(curl, CURLOPT_FORBID_REUSE, (long) fresh);
    curl_easy_setopt(curl, CURLOPT_NOSIGNAL, 1L);
    curl_easy_setopt(curl, CURLOPT_TIMEOUT_MS, timeout);
    curl_easy_setopt(curl, CURLOPT_HTTPHEADER, fields);
    curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, write);
    curl_easy_setopt(curl, CURLOPT_HEADERFUNCTION, headers);
    if (body) {
        curl_easy_setopt(curl, CURLOPT_POSTFIELDS, body);
        curl_easy_setopt(curl, CURLOPT_POSTFIELDSIZE, size);
    }
    int code = curl_easy_perform(curl);
    curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &result->status);
    curl_easy_getinfo(curl, CURLINFO_HTTP_VERSION, &result->version);
    curl_easy_getinfo(curl, CURLINFO_NUM_CONNECTS, &result->connections);
    curl_easy_getinfo(curl, CURLINFO_CONNECT_TIME_T, &result->connect);
    curl_easy_getinfo(curl, CURLINFO_APPCONNECT_TIME_T, &result->crypto);
    curl_easy_getinfo(curl, CURLINFO_STARTTRANSFER_TIME_T, &result->first);
    curl_easy_getinfo(curl, CURLINFO_TOTAL_TIME_T, &result->total);
    curl_easy_getinfo(curl, CURLINFO_PRETRANSFER_TIME_T, &result->pretransfer);
    curl_easy_setopt(curl, CURLOPT_HTTPHEADER, NULL);
    curl_slist_free_all(fields);
    return code;
}
