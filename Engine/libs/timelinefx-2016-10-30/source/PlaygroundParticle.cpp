#include "PlaygroundParticle.h"
#include "TLFXPugiXMLLoader.h"
#include "TextureManagement.h"
#include "RenderingFramework.h"
#include "CKLBNode.h"
#include "CKLBUIParticle.h"
#include "CPFInterface.h"
#include "CKLBUtility.h"
#include "TLFXEffect.h"
#include "unzip.h"

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <strings.h>


typedef char KLBImageSizeCheck[((__SIZEOF_POINTER__ != 8) || (sizeof(KLBImage) == 0xe8)) ? 1 : -1];

static const SVertexEntry particlePositionUVFormat[] = {
    { 1, 0, false, VEC2 | VERTEX },
    { 2, 0, false, VEC2 | TEXTURE },
    { 0, 0, false, END_LIST }
};

static const SVertexEntry particleColorFormat[] = {
    { 3, 0, false, VEC4BYTE | COLOR },
    { 0, 0, false, END_LIST }
};

struct KLBParticleBatch {
    SRenderState*   state;
    s32             vertexCount;
    CTextureUsage*  textures[2];
    s32             uniformIDs[2];
    CBuffer*        buffers[2];
};

struct KLBParticleArchiveStream {
    const u8* data;
    u32       size;
    u32       position;
};

struct KLBParticleDecodedImage {
    typedef s32 (*AllocateCallback)(KLBParticleDecodedImage*);

    struct Destination {
        KLBImage* image;
        u8*       pixels;
    };

    Destination* destination;
    AllocateCallback allocate;
    u8*          pixels;
    u32          byteCount;
    u32          width;
    u32          height;
    u32          pixelBytes;

    static s32 allocatePixels(KLBParticleDecodedImage* image);
};

KLBInnerParticleAsset::~KLBInnerParticleAsset()
{
}

TLFX::XMLLoader*
KLBInnerParticleAsset::CreateLoader() const
{
    return new TLFX::PugiXMLLoader(0);
}

TLFX::AnimImage*
KLBInnerParticleAsset::CreateImage() const
{
    KLBImage* image = new KLBImage();
    image->m_assetPlugin = m_plugin;
    return image;
}





























bool
KLBImage::Load(const char* filename)
{
    // The task supplies replacement pairs as a flat {from, to} array, so the
    // effect's own image names can be redirected without touching the archive.
    CKLBParticleAssetPlugin* plugin = m_assetPlugin;
    s32 aliasCount = plugin->m_imageAliasCount;
    const char** aliases = plugin->m_imageAliases;
    const char* name = filename;
    for (s32 alias = 0; alias < aliasCount; ++alias) {
        if (strcasecmp(name, aliases[alias * 2]) == 0) {
            name = aliases[alias * 2 + 1];
            break;
        }
    }

    bool hasExtension = CKLBUtility::endsWith(name, strlen(name), ".imag", 5);
    if (!m_assetPlugin->loadImageFromArchive(name)) {
        char assetName[512];
        sprintf(assetName, "%s%s", name, hasExtension ? "" : ".imag");

        CKLBAssetManager& assetManager = CKLBAssetManager::getInstance();
        CKLBAbstractAsset* asset =
            assetManager.getAsset(assetManager.getAssetIDFromName(assetName, 'I'));
        klb_assert(asset, "Asset image %s in Particle animation can not be found.", assetName);

        if (asset->getAssetType() == ASSET_TEXTURE) {
            CKLBImageAsset* image =
                static_cast<CKLBTextureAsset*>(asset)->getImage(assetName);
            if (image) {
                image->getTexture()->incrementRefCount();
                m_imageAsset = image->getTexture();
                m_imageMode = (image->m_usageType >> 4) & 3;

                const float* imageUV = image->getUVBuffer();
                for (u32 component = 0; component < 8; ++component) {
                    m_uv[0][component] = imageUV[component];
                }

                SKLBRect rect = *image->getSize();
                buildFrameUV(rect.getWidth(), rect.getHeight());
                m_standardRect = (image->m_usageType >> 4) & 1;
                m_textureUsage[0] = m_imageAsset->m_pTextureUsage;
                return true;
            }
        }

        asset->incrementRefCount();
        asset->decrementRefCount();
        return false;
    }

    return m_assetPlugin->retainLoadedImage(this);
}

KLBImage::~KLBImage()
{
    delete [] m_frameUV;

    if (m_imageAsset) {
        m_imageAsset->decrementRefCount();
    } else {
        CKLBOGLWrapper& renderer = CKLBOGLWrapper::getInstance();

        for (u32 index = 0; index < 2; ++index) {
            CTextureUsage* usage = m_textureUsage[index];
            if (usage) {
                CTexture* texture = static_cast<CTexture*>(usage->pTexture);
                if (usage->releaseReference()) {
                    texture->releaseUsage(usage);
                    renderer.releaseTexture(texture);
                }
            }
        }
    }
}

void
KLBImage::FindRadius()
{
    _maxRadius = std::max(_height, _width) * 0.5f;
}

void
KLBImage::buildFrameUV(s32 textureWidth, s32 textureHeight)
{
    const u32 frameCount = _frames;
    if (frameCount < 2) {
        return;
    }

    const s32 frameWidth = static_cast<s32>(_width);
    const s32 frameHeight = static_cast<s32>(_height);
    m_frameUV = new float[frameCount * 16];
    const float textureWidthFloat = static_cast<float>(textureWidth);
    const float textureHeightFloat = static_cast<float>(textureHeight);
    const float frameWidthFloat = static_cast<float>(frameWidth);
    const float frameHeightFloat = static_cast<float>(frameHeight);

    const float horizontalU =
        (m_uv[0][2] - m_uv[0][0]) / textureWidthFloat;
    const float horizontalV =
        (m_uv[0][3] - m_uv[0][1]) / textureWidthFloat;
    const float verticalU =
        (m_uv[0][6] - m_uv[0][0]) / textureHeightFloat;
    const float verticalV =
        (m_uv[0][7] - m_uv[0][1]) / textureHeightFloat;
    const float frameHorizontalU = frameWidthFloat * horizontalU;
    const float frameHorizontalV = frameWidthFloat * horizontalV;
    const float frameVerticalU = frameHeightFloat * verticalU;
    const float frameVerticalV = frameHeightFloat * verticalV;

    s32 pixelX = 0;
    s32 pixelY = 0;
    float* frameUV = m_frameUV;
    for (s32 frame = 0; frame < _frames; ++frame) {
        const float left =
            m_uv[0][0] + pixelX * horizontalU + pixelY * verticalU;
        const float top =
            m_uv[0][1] + pixelX * horizontalV + pixelY * verticalV;
        frameUV[0] = left;
        frameUV[1] = top;

        const float right = left + frameHorizontalU;
        frameUV[2] = right;
        const float bottom = top + frameHorizontalV;
        frameUV[3] = bottom;
        const float lowerRightU = right + frameVerticalU;
        const float lowerRightV = bottom + frameVerticalV;
        const float lowerLeftU = left + frameVerticalU;
        const float lowerLeftV = top + frameVerticalV;
        float* nextFrameUV = frameUV + 8;
        frameUV[4] = lowerRightU;
        frameUV[5] = lowerRightV;
        frameUV[6] = lowerLeftU;
        frameUV[7] = lowerLeftV;

        pixelX += frameWidth;
        if (pixelX >= textureWidth) {
            pixelX = 0;
            pixelY += frameHeight;
        }
        frameUV = nextFrameUV;
    }

    const float maskHorizontalU =
        (m_uv[1][2] - m_uv[1][0]) / textureWidthFloat;
    const float maskHorizontalV =
        (m_uv[1][3] - m_uv[1][1]) / textureWidthFloat;
    const float maskVerticalU =
        (m_uv[1][6] - m_uv[1][0]) / textureHeightFloat;
    const float maskVerticalV =
        (m_uv[1][7] - m_uv[1][1]) / textureHeightFloat;
    const float maskFrameHorizontalU = frameWidthFloat * maskHorizontalU;
    const float maskFrameHorizontalV = frameWidthFloat * maskHorizontalV;
    const float maskFrameVerticalU = frameHeightFloat * maskVerticalU;
    const float maskFrameVerticalV = frameHeightFloat * maskVerticalV;

    pixelX = 0;
    pixelY = 0;
    for (s32 frame = 0; frame < _frames; ++frame) {
        const float left =
            m_uv[1][0] + pixelX * maskHorizontalU + pixelY * maskVerticalU;
        const float top =
            m_uv[1][1] + pixelX * maskHorizontalV + pixelY * maskVerticalV;
        frameUV[0] = left;
        frameUV[1] = top;

        const float right = left + maskFrameHorizontalU;
        frameUV[2] = right;
        const float bottom = top + maskFrameHorizontalV;
        frameUV[3] = bottom;
        frameUV[4] = right + maskFrameVerticalU;
        frameUV[5] = bottom + maskFrameVerticalV;
        frameUV[6] = left + maskFrameVerticalU;
        frameUV[7] = top + maskFrameVerticalV;
        float* nextFrameUV = frameUV + 8;

        pixelX += frameWidth;
        if (pixelX >= textureWidth) {
            pixelX = 0;
            pixelY += frameHeight;
        }
        frameUV = nextFrameUV;
    }
}

bool
CKLBParticleAssetPlugin::retainLoadedImage(KLBImage* image)
{
    s32 index = m_loadedImageCount;
    if (index < 32) {
        m_currentImage.image = image;
        m_loadedImageCount = index + 1;
        m_loadedImages[index] = m_currentImage;
    } else {
        delete [] m_currentImage.pixels;
    }
    return index < 32;
}

inline KLBParticleMovie::KLBParticleMovie(s32 particleCount)
: TLFX::ParticleManager(particleCount, 1)
, m_particleTextures(0)
, m_vertexCount(0)
, m_currentImage(0)
, m_indexBuffer(0)
, m_positionBuffer(0)
, m_uvColorBuffer(0)
, m_renderCallback()
, m_particleCapacity(particleCount)
{
    m_renderCallback.context = this;
    m_renderCallback.callback = renderCallback;
}

KLBParticleMovie::~KLBParticleMovie()
{
    delete [] m_particleTextures;

    CKLBOGLWrapper& renderer = CKLBOGLWrapper::getInstance();
    if (m_indexBuffer) {
        renderer.releaseIndexBuffer(m_indexBuffer);
    }
    if (m_positionBuffer) {
        renderer.releaseVertexBuffer(m_positionBuffer);
    }
    if (m_uvColorBuffer) {
        renderer.releaseVertexBuffer(m_uvColorBuffer);
    }
}

bool
KLBParticleMovie::setup(CKLBNode* node, u32 renderOrder)
{
    m_particleTextures = new CTextureUsage*[m_particleCapacity];

    CKLBRenderingManager& renderingManager = CKLBRenderingManager::getInstance();
    CKLBRenderState* renderState = renderingManager.allocateCommandState();
    if (renderState) {
        renderState->changeOrder(renderingManager, renderOrder);
        renderState->setStateCallback(&m_renderCallback);
    }
    node->setRender(renderState);
    m_renderNode = node;

    CKLBOGLWrapper& renderer = CKLBOGLWrapper::getInstance();
    s32 particleCount = m_particleCapacity;
    s32 indexCount = particleCount * 6;
    m_indexBuffer = renderer.createIndexBuffer(indexCount, false);
    if (m_indexBuffer) {
        u16* indices = reinterpret_cast<u16*>(m_indexBuffer->updateStart(0));
        for (s32 particle = 0; particle < particleCount; ++particle) {
            u16 vertex = static_cast<u16>(particle * 4);
            *indices++ = vertex;
            *indices++ = vertex + 1;
            *indices++ = vertex + 3;
            *indices++ = vertex + 1;
            *indices++ = vertex + 2;
            *indices++ = vertex + 3;
        }
        m_indexBuffer->updateComplete(indexCount);
        m_indexBuffer->setDrawOffset(0);
    }

    s32 vertexCount = particleCount * 4;
    m_positionBuffer = renderer.createVertexBuffer(vertexCount, particlePositionUVFormat);
    m_uvColorBuffer = renderer.createVertexBuffer(vertexCount, particleColorFormat);

    return renderState
        && m_particleTextures
        && m_indexBuffer
        && m_positionBuffer
        && m_uvColorBuffer;
}

SRenderState*
KLBParticleMovie::renderCallback(void* context)
{
    return static_cast<KLBParticleMovie*>(context)->renderParticles();
}

void
KLBParticleMovie::finishParticleBatch()
{
}

void
KLBParticleMovie::submitParticleBatch(bool switchState, KLBParticleBatch* batch)
{
    CKLBRenderingManager& renderingManager = CKLBRenderingManager::getInstance();
    CKLBOGLWrapper& renderer = CKLBOGLWrapper::getInstance();

    if (switchState) {
        renderer.applyState(batch->state);
    }

    m_positionBuffer->updateComplete(batch->vertexCount);
    m_positionBuffer->setDrawOffset(0);
    m_uvColorBuffer->updateComplete(batch->vertexCount);
    m_uvColorBuffer->setDrawOffset(0);

    renderingManager.draw(
        batch->buffers,
        m_indexBuffer,
        batch->textures,
        batch->uniformIDs,
        (batch->vertexCount >> 2) * 6
    );
}

SRenderState*
KLBParticleMovie::renderParticles()
{
    CKLBRenderingManager& renderingManager = CKLBRenderingManager::getInstance();
    SRenderState* state = 0;
    u32 particleCount = m_vertexCount >> 2;

    if (particleCount) {
        CKLBOGLWrapper::getInstance();

        KLBParticleBatch batch;
        batch.textures[0] = 0;
        batch.textures[1] = 0;
        batch.buffers[0] = m_positionBuffer;
        batch.buffers[1] = m_uvColorBuffer;
        batch.uniformIDs[0] = 1;
        batch.vertexCount = 0;
        batch.state = 0;

        m_uvCursor = m_particleSprite->getSrcUVBuffer();
        m_positionCursor = m_particleSprite->getSrcXYBuffer();
        m_colorCursor = m_particleSprite->getLocalColorBuffer();

        const SMatrix2D& matrix = m_renderNode->m_composedMatrix;
        state = renderingManager.getAdditiveAlphaState();

        for (u32 particle = 0; particle < particleCount; ++particle) {
            u16 stride;
            float* positions = m_positionBuffer->updateStart(1, 0, &stride);
            u32* colors = reinterpret_cast<u32*>(
                m_uvColorBuffer->updateStart(3, 0, 0)
            );

            batch.textures[0] = m_particleTextures[particle];
            if (batch.vertexCount) {
                submitParticleBatch(true, &batch);
            }

            batch.vertexCount = 0;
            batch.state = state;

            float* sourceUV = m_uvCursor;
            float* sourcePosition = m_positionCursor;
            u32* sourceColors = m_colorCursor;
            u32* particleColors = sourceColors;
            sourceColors += 4;

            for (u32 vertex = 0; vertex < 4; ++vertex) {
                float x = sourcePosition[0];
                float y = sourcePosition[1];
                positions[0] = matrix.m_matrix[MAT_A] * x
                             + matrix.m_matrix[MAT_B] * y
                             + matrix.m_matrix[MAT_TX];
                positions[1] = matrix.m_matrix[MAT_C] * x
                             + matrix.m_matrix[MAT_D] * y
                             + matrix.m_matrix[MAT_TY];
                positions[2] = sourceUV[0];
                positions[3] = sourceUV[1];
                *colors++ = particleColors[vertex];

                positions += 4;
                sourceUV += 2;
                sourcePosition += 2;
            }
            m_uvCursor = sourceUV;
            m_positionCursor = sourcePosition;
            m_colorCursor = sourceColors;
            batch.vertexCount += 4;
        }

        if (batch.vertexCount) {
            submitParticleBatch(true, &batch);
        }
    }

    return state;
}

void
KLBParticleMovie::DrawSprite(
    TLFX::AnimImage* sprite,
    float px, float py,
    float frame,
    float x, float y,
    float rotation,
    float scaleX, float scaleY,
    unsigned char r, unsigned char g, unsigned char b,
    float a,
    bool additive)
{
    if (m_vertexCount >= m_particleSprite->getMaxIndexCount()) {
        return;
    }

    KLBImage* image = static_cast<KLBImage*>(sprite);
    u32 alpha = static_cast<u32>(a * 255.0);
    if (image->m_standardRect) {
        s32 alphaScale = static_cast<s32>(alpha)
                       + (static_cast<s32>(alpha) >> 7);
        r = static_cast<unsigned char>((r * alphaScale) >> 8);
        g = static_cast<unsigned char>((g * alphaScale) >> 8);
        b = static_cast<unsigned char>((b * alphaScale) >> 8);
        alpha = additive ? 0 : alpha;
    }

    u32 color = (static_cast<u32>(alpha) << 24)
              | (static_cast<u32>(b) << 16)
              | (static_cast<u32>(g) << 8)
              | r;
    for (u32 vertex = 0; vertex < 4; ++vertex) {
        m_colorCursor[vertex] = color;
    }

    const float* imageUV;
    if (image->_frames == 1) {
        imageUV = image->m_uv[additive ? 1 : 0];
    } else {
        s32 frameIndex = static_cast<s32>(frame);
        if (additive) {
            frameIndex += image->_frames;
        }
        imageUV = image->m_frameUV + frameIndex * 8;
    }
    float firstUV = imageUV[0];
    float* destinationUV = m_uvCursor;
    destinationUV[0] = firstUV;
    for (u32 component = 1; component < 8; ++component) {
        destinationUV[component] = imageUV[component];
    }

    float top = -y * scaleY;
    float bottom = (image->_height - y) * scaleY;
    float left = -x * scaleX;
    float right = (image->_width - x) * scaleX;
    float angle = rotation * 0.01745329251994329577f;
    float cosine = cosf(angle);
    float sine = sinf(angle);
    m_positionCursor[0] = px + left * cosine - top * sine;
    m_positionCursor[1] = py + left * sine + top * cosine;
    m_positionCursor[2] = px + right * cosine - top * sine;
    m_positionCursor[3] = py + right * sine + top * cosine;
    m_positionCursor[4] = px + right * cosine - bottom * sine;
    m_positionCursor[5] = py + right * sine + bottom * cosine;
    m_positionCursor[6] = px + left * cosine - bottom * sine;
    m_positionCursor[7] = py + left * sine + bottom * cosine;

    bool useMaskTexture = additive && image->_blendModes == 3;
    CTextureUsage* texture = image->m_textureUsage[useMaskTexture ? 1 : 0];
    m_particleTextures[m_vertexCount >> 2] = texture;

    m_uvCursor += 8;
    m_positionCursor += 8;
    m_vertexCount += 4;
    m_colorCursor += 4;
    m_currentImage = image;
}

void
KLBParticleMovie::beginParticleBatch()
{
    m_particleSprite->mark(
        CKLBDynSprite::MARK_CHANGE_XY
        | CKLBDynSprite::MARK_CHANGE_UV
        | FLAG_BUFFERSHIFT
        | FLAG_COLORUPDATE
    );
    m_uvCursor = m_particleSprite->getSrcUVBuffer();
    m_positionCursor = m_particleSprite->getSrcXYBuffer();
    m_indexCursor = m_particleSprite->getSrcIndexBuffer();
    m_colorCursor = m_particleSprite->getLocalColorBuffer();
    m_vertexCount = 0;
    m_currentTexture = 0;
}

void*
particleArchiveOpen(void* stream)
{
    return stream;
}

size_t
particleArchiveRead(void*, KLBParticleArchiveStream* stream, void* buffer, size_t byteCount)
{
    u32 end = stream->position + static_cast<u32>(byteCount);
    if (end > stream->size) {
        end = stream->size;
    }

    u32 readSize = end - stream->position;
    if (readSize) {
        std::memcpy(buffer, stream->data + stream->position, readSize);
    }
    stream->position = end;
    return readSize;
}

s32
particleArchiveClose(void*, void*)
{
    return 0;
}

s32
particleArchiveError(void*, void*)
{
    return 0;
}

long
particleArchiveTell(void*, KLBParticleArchiveStream* stream)
{
    return stream->position;
}




























s32
particleArchiveSeek(void*, KLBParticleArchiveStream* stream, s32 offset, s32 origin)
{
    if (origin == 1) {
        stream->position += offset;
    } else if (origin == 0) {
        stream->position = offset;
    } else if (origin == 2) {
        stream->position = stream->size - offset;
    } else {
        klb_assertAlways("ZIP Undefined seek mode.");
    }
    return 0;
}

s32
particleArchiveWrite(void*, void*, const void*, size_t)
{
    return 0;
}

#include "RectangleBinPack/Rect.cpp"
#include "RectangleBinPack/MaxRectsBinPack.cpp"

// Copies one decoded image plane into the shared atlas surface and writes the
// plane's UV rectangle back into the image. Blend mode 2 (and every explicit
// second plane) addresses the image's masked UV set.
void
CKLBParticleAssetPlugin::blitImagePlane(ImageLoadRecord* record, bool premultiplied, s32 plane)
{
    bool maskPlane = (plane == 1) || (record->image->_blendModes == 2);
    s32 pixelCount = record->width * record->height;

    if (premultiplied && plane == 0) {
        u8* texel = record->pixels;
        for (s32 n = 0; n < pixelCount; ++n) {
            u32 scale = texel[3] + (texel[3] >> 7);
            texel[0] = (texel[0] * scale) >> 8;
            texel[1] = (texel[1] * scale) >> 8;
            texel[2] = (texel[2] * scale) >> 8;
            texel += 4;
        }
    }

    if (premultiplied && maskPlane) {
        u8* texel = record->pixels;
        for (s32 n = 0; n < pixelCount; ++n) {
            texel[3] = 0;
            texel += 4;
        }
    }

    KLBImage* image = record->image;
    image->m_standardRect = premultiplied;

    const u8* pixels = record->pixels;
    s32 left = (s16)record->x[plane];
    s32 top = (s16)record->y[plane];
    u32 atlasWidth = m_atlasWidth;
    u32 atlasHeight = m_atlasHeight;
    s32 destinationStride = atlasWidth * 4;
    u8* destination = m_atlasPixels + (top * atlasWidth + left) * 4;
    s32 sourceStride = record->width * record->channelCount;
    float horizontalScale = 1.0f / (float)atlasWidth;
    float verticalScale = 1.0f / (float)atlasHeight;
    float* uv = image->m_uv[0] + (maskPlane ? 8 : 0);
    uv[0] = left * horizontalScale;
    uv[1] = top * verticalScale;

    if (!record->rotated[plane]) {
        for (s32 row = 0; row < record->height; ++row) {
            const u8* source = pixels + row * sourceStride;
            const u8* sourceEnd = source + sourceStride;
            u8* line = destination;
            while (source < sourceEnd) {
                *line++ = *source++;
                *line++ = *source++;
                *line++ = *source++;
                *line++ = *source++;
            }
            destination += destinationStride;
        }
        uv[2] = uv[0] + record->width * horizontalScale;
        uv[3] = uv[1];
        uv[6] = uv[0];
        uv[7] = uv[1] + record->height * verticalScale;
        uv[4] = uv[2];
        uv[5] = uv[7];
    } else {
        for (s32 row = 0; row < record->height; ++row) {
            const u8* source = pixels + row * sourceStride;
            const u8* sourceEnd = source + sourceStride;
            u8* column = destination;
            while (source < sourceEnd) {
                column[0] = *source++;
                column[1] = *source++;
                column[2] = *source++;
                column[3] = *source++;
                column += destinationStride;
            }
            destination += 4;
        }
        uv[2] = uv[0];
        uv[3] = uv[1] + record->width * verticalScale;
        uv[6] = uv[0] + record->height * horizontalScale;
        uv[7] = uv[1];
        uv[4] = uv[6];
        uv[5] = uv[3];
    }
}













// Every image the archive produced is packed into one square-ish atlas. Images
// that do not fit start a new atlas page; the surface is uploaded once per page
// and the decoded source pixels are released as soon as they are resident.
bool
CKLBParticleAssetPlugin::packLoadedImages()
{
    if (!m_loadedImageCount) {
        return true;
    }

    s32 area = 0;
    for (s32 index = 0; index < m_loadedImageCount; ++index) {
        ImageLoadRecord& record = m_loadedImages[index];
        bool twoPlanes = (record.image->_blendModes == 3);
        record.planeCount = 0;
        area += (record.width * record.height) << (twoPlanes ? 1 : 0);
    }

    s32 atlasWidth = CKLBUtility::nearest2Pow((s32)sqrtf((float)area));
    s32 atlasHeight = atlasWidth >> 1;
    if (atlasHeight * atlasWidth <= area) {
        atlasHeight = atlasWidth;
    }
    if (atlasWidth > 2048) {
        atlasWidth = 2048;
    }
    if (atlasHeight > 2048) {
        atlasHeight = 2048;
    }

    rbp::MaxRectsBinPack packer;
    s32 page = 0;
    packer.Init(atlasWidth, atlasHeight, true);
    bool packed = true;
    bool secondPlane = false;
    s32 restartIndex = -1;
    s32 index = 0;
    while (index < m_loadedImageCount && packed) {
        ImageLoadRecord& record = m_loadedImages[index];
        rbp::Rect placed = packer.Insert(
            record.width, record.height,
            rbp::MaxRectsBinPack::RectBestShortSideFit);
        if (placed.height > 0) {
            u8 plane = record.planeCount;
            record.x[plane] = (u16)placed.x;
            record.y[plane] = (u16)placed.y;
            record.rotated[plane] = (placed.width != record.width);
            record.page[plane] = (u8)page;
            record.planeCount++;

            if (secondPlane) {
                ++index;
                secondPlane = false;
            } else {
                switch (record.image->_blendModes) {
                case 0:
                case 1:
                case 2:
                    ++index;
                    break;
                case 3:
                    secondPlane = true;
                    break;
                }
            }
        } else if (restartIndex == index) {
            packed = false;
        } else {
            ++page;
            restartIndex = index;
            packer.Init(atlasWidth, atlasHeight, true);
        }
    }

    if (!packed) {
        return false;
    }

    CKLBOGLWrapper& renderer = CKLBOGLWrapper::getInstance();
    s32 byteCount = atlasWidth * atlasHeight * 4;
    u8* atlas = new u8[byteCount];
    memset(atlas, 0, byteCount);
    m_atlasWidth = atlasWidth;
    m_atlasHeight = atlasHeight;
    m_atlasPixels = atlas;

    CTexture* texture = 0;
    CTextureUsage* usage = 0;
    s32 currentPage = -1;
    for (s32 index = 0; index < m_loadedImageCount; ++index) {
        ImageLoadRecord& record = m_loadedImages[index];
        for (s32 plane = 0; plane < record.planeCount; ++plane) {
            if (record.page[plane] != currentPage) {
                currentPage = record.page[plane];
                if (texture) {
                    texture->updateTexture(0, 0, atlasWidth, atlasHeight, atlas, byteCount);
                }
                texture = renderer.createTexture(
                    atlasWidth, atlasHeight, GL_UNSIGNED_BYTE,
                    CKLBOGLWrapper::RGBA, NULL, 0, CKLBOGLWrapper::TEX_NONE, 0, NULL);
                if (!texture) {
                    packed = false;
                    break;
                }
                usage = texture->createUsage();
                if (!usage) {
                    packed = false;
                    texture = 0;
                    break;
                }
                usage->referenceCount = 0;
                usage->setSampling(CTextureUsage::LINEAR, CTextureUsage::LINEAR);
                usage->setWrapping(CTextureUsage::CLAMP_TO_EDGE, CTextureUsage::CLAMP_TO_EDGE);
            }
            record.image->m_textureUsage[plane] = usage;
            usage->referenceCount++;
            blitImagePlane(&record, true, plane);
        }
        if (!texture) {
            break;
        }
    }

    for (s32 index = 0; index < m_loadedImageCount; ++index) {
        delete [] m_loadedImages[index].pixels;
    }
    if (texture) {
        texture->updateTexture(0, 0, atlasWidth, atlasHeight, atlas, byteCount);
    }
    for (s32 index = 0; index < m_loadedImageCount; ++index) {
        ImageLoadRecord& record = m_loadedImages[index];
        record.image->buildFrameUV(record.width, record.height);
    }
    delete [] atlas;
    return packed;
}

s32
KLBParticleDecodedImage::allocatePixels(KLBParticleDecodedImage* image)
{
    u32 size = image->width * image->height * image->pixelBytes;
    size = (size + 3) & ~3U;
    image->pixels = new u8[size];
    image->byteCount = size;
    image->destination->pixels = image->pixels;
    return 1;
}

// Images referenced by an effect are normally stored inside the effect archive
// itself. The archive is re-opened over the plugin's own stream cursor for every
// requested name, decoded straight into the pending load record, and expanded to
// RGBA when the decoder reports three channels.
bool
CKLBParticleAssetPlugin::loadImageFromArchive(const char* name)
{
    zlib_filefunc_def archiveFunctions;
    archiveFunctions.opaque      = reinterpret_cast<KLBParticleArchiveStream*>(&m_stream);
    archiveFunctions.zopen_file  = (open_file_func)particleArchiveOpen;
    archiveFunctions.zclose_file = (close_file_func)particleArchiveClose;
    archiveFunctions.zerror_file = (testerror_file_func)particleArchiveError;
    archiveFunctions.zseek_file  = (seek_file_func)particleArchiveSeek;
    archiveFunctions.ztell_file  = (tell_file_func)particleArchiveTell;
    archiveFunctions.zread_file  = (read_file_func)particleArchiveRead;
    archiveFunctions.zwrite_file = (write_file_func)particleArchiveWrite;
    m_streamPosition = 0;

    bool loaded = false;
    unzFile archiveFile = unzOpen2(NULL, &archiveFunctions);
    if (archiveFile) {
        if (unzGoToFirstFile(archiveFile) == UNZ_OK) {
            bool found = false;
            while (!found) {
                unz_file_info entry;
                char entryName[260];
                if (unzGetCurrentFileInfo(archiveFile, &entry, entryName,
                                          sizeof(entryName), NULL, 0, NULL, 0) != UNZ_OK) {
                    break;
                }
                if (strcasecmp(entryName, name) == 0) {
                    u32 size = entry.uncompressed_size;
                    u8* buffer = new u8[size];
                    if (unzOpenCurrentFile(archiveFile) == UNZ_OK) {
                        if (unzReadCurrentFile(archiveFile, buffer, size) == (s32)size) {
                            u32 channelCount;
                            KLBParticleDecodedImage decoded;
                            decoded.destination = 0;
                            decoded.allocate = 0;
                            decoded.pixels = 0;
                            decoded.byteCount = 0;
                            decoded.destination =
                                (KLBParticleDecodedImage::Destination*)&m_currentImage;
                            decoded.allocate = KLBParticleDecodedImage::allocatePixels;

                            loaded = decodeTextureImage(
                                buffer, size, 0, 0,
                                m_currentImage.pixels, 0,
                                &channelCount,
                                (TextureDecodeTarget*)&decoded);
                            if (loaded) {
                                if (channelCount == 3) {
                                    s32 pixelCount = decoded.width * decoded.height;
                                    u8* rgba = new u8[pixelCount * 4];
                                    channelCount = 4;
                                    u8* destination = rgba;
                                    const u8* source = m_currentImage.pixels;
                                    for (s32 pixel = 0; pixel < pixelCount; ++pixel) {
                                        *destination++ = *source++;
                                        *destination++ = *source++;
                                        *destination++ = *source++;
                                        *destination++ = 0xff;
                                    }
                                    delete [] m_currentImage.pixels;
                                    m_currentImage.pixels = rgba;
                                }
                                m_currentImage.width = decoded.width;
                                m_currentImage.height = decoded.height;
                                m_currentImage.channelCount = channelCount;
                                m_currentImage.image = 0;
                            }
                            found = true;
                        }
                        unzCloseCurrentFile(archiveFile);
                    }
                    delete [] buffer;
                }
                if (unzGoToNextFile(archiveFile) != UNZ_OK) {
                    break;
                }
            }
        }
        unzClose(archiveFile);
    }
    return loaded;
}





































































































































































































































































































































































































































































































































































































































































































































































































































































































































CKLBAbstractAsset*
CKLBParticleAssetPlugin::loadAsset(u8* stream, size_t streamSize)
{
    CKLBParticleAsset* asset = new CKLBParticleAsset();
    if (asset) {
        m_loadedImageCount = 0;

        KLBInnerParticleAsset* library = new KLBInnerParticleAsset();
        asset->m_library = library;
        library->m_plugin = this;

        zlib_filefunc_def archiveFunctions;
        KLBParticleArchiveStream archive;
        archive.size = streamSize;
        archive.data = stream;
        archive.position = 0;

        archiveFunctions.opaque      = &archive;
        archiveFunctions.zopen_file  = (open_file_func)particleArchiveOpen;
        archiveFunctions.zclose_file = (close_file_func)particleArchiveClose;
        archiveFunctions.zerror_file = (testerror_file_func)particleArchiveError;
        archiveFunctions.zseek_file  = (seek_file_func)particleArchiveSeek;
        archiveFunctions.ztell_file  = (tell_file_func)particleArchiveTell;
        archiveFunctions.zread_file  = (read_file_func)particleArchiveRead;
        archiveFunctions.zwrite_file = (write_file_func)particleArchiveWrite;

        m_streamSize = streamSize;
        m_stream = stream;
        m_streamPosition = 0;

        unzFile archiveFile = unzOpen2(NULL, &archiveFunctions);
        if (archiveFile) {
            if (unzGoToFirstFile(archiveFile) == UNZ_OK) {
                do {
                    unz_file_info entry;
                    char entryName[260];
                    if (unzGetCurrentFileInfo(archiveFile, &entry, entryName,
                                              sizeof(entryName), NULL, 0, NULL, 0) != UNZ_OK) {
                        break;
                    }
                    if (strcasecmp(entryName, "data.xml") == 0) {
                        u32 size = entry.uncompressed_size;
                        u8* buffer = new u8[size];
                        if (unzOpenCurrentFile(archiveFile) == UNZ_OK) {
                            if (unzReadCurrentFile(archiveFile, buffer, size) == (s32)size) {
                                if (asset->m_library->Load((const char*)buffer, size, true)) {
                                    unzCloseCurrentFile(archiveFile);
                                    unzClose(archiveFile);
                                    delete [] buffer;
                                    return packLoadedImages() ? asset : NULL;
                                }
                                klb_assertAlways("FAIL LOADING ASSET PARTICLES SETUP");






                            }
                            unzCloseCurrentFile(archiveFile);
                        }
                        delete [] buffer;
                    }
                } while (unzGoToNextFile(archiveFile) == UNZ_OK);
            }
            unzClose(archiveFile);
        }
        delete asset;
    }
    klb_assertAlways("Fail to Load Particle Asset.");
}

CKLBParticleAsset::~CKLBParticleAsset()
{
    delete m_library;
}

CKLBParticleAssetPlugin::CKLBParticleAssetPlugin()
: m_atlasPixels(0)
{
}

CKLBParticleAssetPlugin::~CKLBParticleAssetPlugin()
{
}

void
CKLBParticleAssetPlugin::setImageAliases(const char** aliases, s32 aliasCount)
{
    m_imageAliases = aliases;
    m_imageAliasCount = aliasCount;
}

enum {
	UI_PARTICLE_SKIP = 0,
	UI_PARTICLE_INFO
};

static IFactory::DEFCMD cmd[] = {
	{ "UI_PARTICLE_SKIP", UI_PARTICLE_SKIP },
	{ "UI_PARTICLE_INFO", UI_PARTICLE_INFO },
	{ NULL, 0 }
};

static CKLBTaskFactory<CKLBUIParticle> factory(
	"UI_Particle", 0x00080086, cmd);

// Allowed Property Keys
CKLBLuaPropTask::PROP_V2 CKLBUIParticle::ms_propItems[] = {
    UI_BASE_PROP,
    { "order", UINTEGER, (setBoolT)&CKLBUIParticle::setOrder, (getBoolT)&CKLBUIParticle::getOrder, 0 },
    { "asset", R_STRING, NULL,                                 (getBoolT)&CKLBUIParticle::getAsset, 0 }
};

const char*
CKLBUIParticle::getAsset()
{
	return m_assetName;
}

CKLBUIParticle::CKLBUIParticle()
: CKLBUITask(P_UIAFTER)
, m_frameSteps(1)
, m_assetName(NULL)
, m_movie(NULL)
, m_effect(NULL)
, m_textureNames(NULL)
, m_textureNameCount(0)
, m_asset(NULL)
{
	m_newScriptModel = true;
}

CKLBUIParticle::~CKLBUIParticle()
{
}

u32
CKLBUIParticle::getClassID()
{
	return 0x00080086;
}

CKLBUIParticle*
CKLBUIParticle::create(CKLBUITask* parent, CKLBNode* node,
					  u32 order, float x, float y,
					  const char* assetName, const char* effectName,
					  u32 particleCount)
{
	CKLBUIParticle* task = KLBNEW(CKLBUIParticle);
	if(!task) { return NULL; }

	if(!task->init(parent, node, order, x, y,
				   assetName, effectName, particleCount)) {
		KLBDELETE(task);
		return NULL;
	}
	return task;
}

bool
CKLBUIParticle::init(CKLBUITask* parent, CKLBNode* node,
					u32 order, float x, float y,
					const char* assetName, const char* effectName,
					u32 particleCount)
{
	if(!setupNode()) { return false; }

	bool result = initCore(order, x, y, assetName, effectName, particleCount);
	result = registUI(parent, result);
	if(node) {
		parent->getNode()->removeNode(getNode());
		node->addNode(getNode());
	}
	return result;
}



bool
CKLBUIParticle::initCore(u32 order, float x, float y,
                         const char* assetName, const char* effectName,
                         u32 particleCount)
{
    u32 indexCount = particleCount * 6;
    if (indexCount >= 0x10000) {
        klb_assert(((s32)order) >= 0, "Particle Count too big. Max 10922 (6 index, 4 vertice per particle < 65k)");
        return false;
    }

    if(!setupPropertyList((const char**)ms_propItems, SizeOfArray(ms_propItems))) {
        return false;
    }

    setInitPos(x, y);

    klb_assert(((s32)order) >= 0, "Order Problem");
    m_order = order;
    setStrC(m_assetName, assetName);

    CKLBNode* node = getNode();
    node->setRenderSlotCount(1);

    CKLBRenderingManager& render = CKLBRenderingManager::getInstance();
    CKLBDynSprite* sprite = render.allocateCommandDynSprite(
        (u16)(particleCount * 4), (u16)indexCount, 0);

    CKLBAssetManager& assetManager = CKLBAssetManager::getInstance();
    CKLBParticleAssetPlugin* plugin =
        static_cast<CKLBParticleAssetPlugin*>(assetManager.getPlugin('C'));
    plugin->setImageAliases((const char**)m_textureNames, m_textureNameCount);

    CKLBAbstractAsset* asset = assetManager.loadAssetByFileName(assetName, plugin, false, false);
    if(!asset) { return false; }
    if(asset->getAssetType() != static_cast<ASSET_TYPE>(14)) { return false; }
    m_asset = (CKLBParticleAsset*)asset;
    asset->incrementRefCount();

    m_movie = new KLBParticleMovie(particleCount);
    bool result = m_movie->setup(node, m_order);
    // setup() publishes the movie through the node, so re-read the member.
    if(!m_movie) { return false; }

    IClientRequest& client = CPFInterface::getInstance().client();
    s32 screenWidth = client.getPhysicalScreenWidth();
    s32 screenHeight = client.getPhysicalScreenHeight();
    m_movie->SetScreenSize(screenWidth, screenHeight);



























    m_libraryEffect = m_asset->m_library->GetEffect(effectName);
    klb_assert(m_libraryEffect, "Fail to find effect '%s'.", effectName);

    TLFX::Effect* effect = new TLFX::Effect(*m_libraryEffect, m_movie, false);
    effect->SetPosition(0.0f, 0.0f);
    m_movie->AddEffect(effect, 0);
    m_movie->m_particleSprite = sprite;
    m_effect = effect;

    return (sprite != NULL) && result;
}

bool
CKLBUIParticle::initUI(CLuaState& lua)
{
	int argc = lua.numArgs();
	if(argc < 7 || argc > 8) { return false; }

	float x = lua.getFloat(3);
	float y = lua.getFloat(4);
	if(argc >= 8) {
		m_textureNames = (char**)replaceAssets(lua, 8, &m_textureNameCount);
	}

	u32 order = lua.getInt(2);
	const char* assetName = lua.getString(5);
	const char* effectName = lua.getString(6);
	u32 particleCount = lua.getInt(7);
	return initCore(order, x, y, assetName, effectName, particleCount);
}

int
CKLBUIParticle::commandUI(CLuaState& lua, int argc, int cmd)
{
	switch(cmd)
	{
	case UI_PARTICLE_SKIP:
		{
			bool restarted = false;
			if(argc >= 3) {
				if(argc >= 4 && lua.getBool(4)) {
					// Restart the effect from a fresh instance of the library template.
					m_movie->ClearAll();
					TLFX::Effect* library = m_libraryEffect;
					TLFX::Effect* effect = new TLFX::Effect(*library, m_movie, false);
					effect->SetPosition(0.0f, 0.0f);
					m_movie->AddEffect(effect, 0);
					m_effect = effect;
					restarted = true;
				}
				s32 frameSteps = lua.getInt(3);
				m_frameSteps = (frameSteps > 0) ? frameSteps : 1;
			}
			lua.retBoolean(restarted);
		}
		break;
	case UI_PARTICLE_INFO:
		lua.retInt(0);
		lua.retFloat(0.0f);
		return 2;
	}
	return 1;
}

void
CKLBUIParticle::execute(u32)
{
	for (s32 frame = 0; frame < m_frameSteps; ++frame) {
		m_movie->Update();
	}
	if (m_frameSteps > 1) {
		m_frameSteps = 1;
	}

	m_movie->beginParticleBatch();
	m_movie->DrawParticles(1.0f, -1);
	m_movie->finishParticleBatch();
	getNode()->markUpColor();
}

void
CKLBUIParticle::dieUI()
{
	CKLBRenderingManager& render = CKLBRenderingManager::getInstance();
	render.releaseCommand(m_movie->m_particleSprite);

	delete m_movie;

	if (m_asset) {
		m_asset->decrementRefCount();
		m_asset = NULL;
	}

	delete [] m_assetName;

	for (s32 index = 0; index < (m_textureNameCount << 1); ++index) {
		delete [] m_textureNames[index];
	}
	delete [] m_textureNames;
}
