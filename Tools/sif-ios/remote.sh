#!/bin/sh
# Run Tools/sif-ios/build.py on a Mac over ssh and fetch its results.
#
#   Tools/sif-ios/remote.sh [host] [build.py arguments...]
#
# Replaces <host>:<dir>/src with the parts of this tree the build reads (a
# tar stream over ssh; the other ports, the C# runtime and the unused
# library copies are left out), runs the build into <dir>/out and copies
# results.{md,json}, logs/, and the link results (link/, diagnostic/,
# libs/*.a) back to ./sif-ios-out (or $SIF_IOS_OUT).
# <dir> is $SIF_IOS_REMOTE_DIR (a path on the Mac, ~ allowed), by default
# ~/sif-ios-build; give each concurrent user their own. Nothing outside it
# is touched on the Mac. SIF_IOS_DEVELOPER_DIR names the Xcode to build with (a path on
# the Mac, ~ allowed), e.g. an expanded Xcode 13.2.1's Contents/Developer;
# unset, the Mac's selected Xcode is used. SIF_IOS_FETCH_OBJECTS=1 also
# copies back objects/ (the .o files, for Tools/sif-ios/compare.py).
set -eu
HOST=${1:-10.8.0.12}
[ $# -gt 0 ] && shift
REPO=$(cd "$(dirname "$0")/../.." && pwd)
LOCAL_OUT=${SIF_IOS_OUT:-$REPO/sif-ios-out}
RDIR=${SIF_IOS_REMOTE_DIR:-'$HOME/sif-ios-build'}

cd "$REPO"
tar -czf - \
    --exclude=Engine/porting/Win32 --exclude=Engine/porting/OSX \
    --exclude=Engine/porting/iOS/curl \
    --exclude=Engine/porting/Android/jni/curl-7.29.0 \
    --exclude=Engine/porting/Android/jni/luajit-2.0.1 \
    --exclude=Engine/libs/mono --exclude=Engine/libs/RuntimeCSharp \
    --exclude=Engine/libs/freeType --exclude=Engine/libs/curl-7.29.0-minimal \
    --exclude=Engine/libs/curl-7.60.0/lib --exclude=Engine/libs/curl-7.60.0/src \
    --exclude=Engine/libs/curl-7.60.0/docs --exclude=Engine/libs/curl-7.60.0/tests \
    --exclude=Engine/libs/libfreetype2/builds --exclude=Engine/libs/libfreetype2/obj \
    --exclude=Engine/libs/libfreetype2/docs \
    Engine/include Engine/source Engine/libs Engine/porting \
    Projects/LoveLive/src Tools/sif-android Tools/sif-ios |
ssh "$HOST" "rm -rf $RDIR/src && mkdir -p $RDIR/src && tar -xzf - -C $RDIR/src"
ssh "$HOST" "cd $RDIR/src && ${SIF_IOS_DEVELOPER_DIR:+DEVELOPER_DIR=$SIF_IOS_DEVELOPER_DIR} python3 Tools/sif-ios/build.py --out $RDIR/out $*"
mkdir -p "$LOCAL_OUT"
FETCH="results.md results.json logs"
[ "${SIF_IOS_FETCH_OBJECTS:-0}" = 1 ] && FETCH="$FETCH objects"
ssh "$HOST" "cd $RDIR/out && tar -czf - $FETCH \$(ls -d link diagnostic libs/*.a 2>/dev/null)" |
    tar -xzf - -C "$LOCAL_OUT"
echo "results in $LOCAL_OUT"
