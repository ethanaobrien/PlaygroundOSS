# libcurl 7.60.0 static library, NDK r11c GCC 4.9, using the generated
# config/x86_64-android/curl_config.h (see the tree's SIF_PROVENANCE.md).
LOCAL_PATH := $(call my-dir)/..

include $(CLEAR_VARS)
LOCAL_MODULE    := curl
# Archive members in lib/Makefile.inc order (vauth, vtls, then the rest), as
# curl's own build makes libcurl.a: the shipped .text has the members in the
# order the linker pulls them from an archive in that order.
include $(LOCAL_PATH)/lib/Makefile.inc
LOCAL_SRC_FILES := $(addprefix lib/,$(LIB_VAUTH_CFILES) $(LIB_VTLS_CFILES) $(LIB_CFILES))
LOCAL_C_INCLUDES := $(LOCAL_PATH)/config/$(TARGET_ARCH_ABI)-android $(LOCAL_PATH)/include $(LOCAL_PATH)/lib
# -Wwrite-strings is in curl's own warning set (configure --enable-warnings).
# In C it also gives string literals the type const char[], which changes how
# GCC 4.9 coalesces the 'p ? p : ""' arguments of Curl_http's request line.
LOCAL_CFLAGS    := -DHAVE_CONFIG_H -DBUILDING_LIBCURL -DCURL_STATICLIB -Wwrite-strings
include $(BUILD_STATIC_LIBRARY)
