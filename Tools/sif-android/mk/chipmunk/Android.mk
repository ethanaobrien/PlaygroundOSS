# Chipmunk2D static library, NDK r11c GCC 4.9.
#
# Staged as <stage>/Chipmunk2D/android/jni/Android.mk and run from
# <stage>/Chipmunk2D/android, so that sources are named "./../src//cpX.c":
# that is the __FILE__ the shipped cpAssertHard strings carry.
LOCAL_PATH := .

SRC := ../src/
include $(CLEAR_VARS)
LOCAL_MODULE    := chipmunk
LOCAL_SRC_FILES := $(filter-out %/cpHastySpace.c,$(sort $(wildcard $(SRC)/*.c)))
LOCAL_C_INCLUDES := $(LOCAL_PATH)/../include
LOCAL_CFLAGS    := -std=gnu99
include $(BUILD_STATIC_LIBRARY)
