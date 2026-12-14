// Decoders for texture data and grid cells.

#include "jpeglib.h"
#include "png.h"
#include <setjmp.h>

struct GridTextureJpegError {
	jpeg_error_mgr	manager;
	jmp_buf			recovery;
};

struct GridTexturePngSource {
	const u8* cursor;
	u32 consumed;
	u32 remaining;
};

static void fct_jpg_init_source(j_decompress_ptr)
{
}

static boolean fct_jpg_fill_input_buffer(j_decompress_ptr)
{
	return TRUE;
}

static void fct_jpg_skip_input_data(j_decompress_ptr decoder, long byteCount)
{
	if (byteCount > 0) {
		decoder->src->next_input_byte += byteCount;
		decoder->src->bytes_in_buffer -= byteCount;
	}
}

static void fct_jpg_term_source(j_decompress_ptr)
{
}

static void PNGReadStream(
	png_structp decoder,
	png_bytep destination,
	u32 byteCount
)
{
	GridTexturePngSource* source =
		static_cast<GridTexturePngSource*>(png_get_io_ptr(decoder));
	if (source->remaining < byteCount) {
		png_error(decoder, "EOF");
	}

	for (u32 index = 0; index < byteCount; index++) {
		destination[index] = source->cursor[index];
	}
	source->cursor += byteCount;
	source->remaining -= byteCount;
}

bool decodePNGStream(u8* source, u32 sourceSize, u32 expectedWidth, u32 expectedHeight, u8* pixels, u32 byteCount, u32* channelCount, TextureDecodeTarget* target)
{
	png_structp decoder = NULL;
	png_infop information = NULL;
	*channelCount = 0;
	bool failed = true;
	if (!png_sig_cmp(source, 0, 8)) {
		decoder = png_create_read_struct(PNG_LIBPNG_VER_STRING, NULL, NULL, NULL);
		if (decoder) {
			information = png_create_info_struct(decoder);
			if (information && !setjmp(png_jmpbuf(decoder))) {
				GridTexturePngSource input;
				input.cursor = source;
				input.remaining = sourceSize;
				input.consumed = 0;
				png_set_read_fn(decoder, &input, reinterpret_cast<png_rw_ptr>(PNGReadStream));
				png_read_info(decoder, information);
				const u32 width = png_get_image_width(decoder, information);
				const s32 height = png_get_image_height(decoder, information);
				png_bytep* rows = KLBNEWA(png_bytep, height);
				if ((!expectedWidth || width == expectedWidth) && (!expectedHeight || height == expectedHeight)) {
					const u8 bitDepth = png_get_bit_depth(decoder, information);
					u32 channels = png_get_channels(decoder, information);
					const u8 colorType = png_get_color_type(decoder, information);
					bool grayscale = false;
					switch (colorType) {
					case PNG_COLOR_TYPE_GRAY:
					case PNG_COLOR_TYPE_GRAY_ALPHA:
						grayscale = true;
						break;
					case PNG_COLOR_TYPE_PALETTE:
						png_set_palette_to_rgb(decoder);
						channels = 3;
						break;
					}
					if (target) {
						target->width = width;
						target->height = height;
						target->channelCount = channels;
						if (target->allocate) {
							target->pixels = pixels;
							if (target->allocate(target)) {
								pixels = target->pixels;
								byteCount = target->byteCount;
							}
						}
					}
					failed = false;
					if (byteCount) {
						const u32 requiredBytes = width * height * channels;
						if (requiredBytes > byteCount) {
							failed = true;
						} else {
							failed = grayscale;
						}
					} else {
						pixels = KLBNEWA(u8, width * height * channels);
					}
					if (!failed) {
						if (png_get_valid(decoder, information, PNG_INFO_tRNS)) {
							png_set_tRNS_to_alpha(decoder);
							channels++;
						}
						if (bitDepth == 16) {
							png_set_strip_16(decoder);
						}
						png_set_interlace_handling(decoder);
						png_read_update_info(decoder, information);
						for (s32 row = 0; row < height; row++) {
							const u32 line = (u32)row;
							rows[line] = pixels + line * width * channels;
						}
						png_read_image(decoder, rows);
						png_read_end(decoder, information);
						*channelCount = channels;
					}
				}
				KLBDELETEA(rows);
			}
		}
		png_destroy_read_struct(&decoder, &information, NULL);
	}
	return !failed;
}

void gridTextureJpegSetSource(j_decompress_ptr decoder, const u8* data, size_t size)
{
	if (!decoder->src) {
		decoder->src = reinterpret_cast<jpeg_source_mgr*>(decoder->mem->alloc_small(reinterpret_cast<j_common_ptr>(decoder), JPOOL_PERMANENT, sizeof(jpeg_source_mgr)));
	}
	decoder->src->init_source = fct_jpg_init_source;
	decoder->src->fill_input_buffer = fct_jpg_fill_input_buffer;
	decoder->src->skip_input_data = fct_jpg_skip_input_data;
	decoder->src->resync_to_restart = jpeg_resync_to_restart;
	decoder->src->term_source = fct_jpg_term_source;
	decoder->src->bytes_in_buffer = size;
	decoder->src->next_input_byte = data;
}

void jpegErrorExit(j_common_ptr decoder)
{
	GridTextureJpegError* error = reinterpret_cast<GridTextureJpegError*>(decoder->err);
	longjmp(error->recovery, 1);
}

static bool isFalse(boolean flag)
{
	return flag == FALSE;
}

static bool decodeJPGStream(const u8* stream, u32 streamSize, u32 expectedWidth, u32 expectedHeight, u8* pixels, u32 capacity, u32* channelCount)
{
	JSAMPROW rows[1];
	jpeg_decompress_struct decoder;
	GridTextureJpegError error;

	decoder.err = jpeg_std_error(&error.manager);
	error.manager.error_exit = jpegErrorExit;
	if (setjmp(error.recovery)) {
		jpeg_destroy_decompress(&decoder);
		return true;
	}

	jpeg_create_decompress(&decoder);
	gridTextureJpegSetSource(&decoder, stream, streamSize);
	jpeg_read_header(&decoder, TRUE);
	jpeg_start_decompress(&decoder);

	boolean unsupported = FALSE;
	const u32 width = decoder.output_width;
	const u32 height = decoder.output_height;
	const u32 sourceChannels = decoder.num_components;
	// Only greyscale and RGB sources can be expanded into the RGB cell layout.
	if (sourceChannels != 1 && sourceChannels != 3) {
		unsupported = TRUE;
	}

	const u32 pixelCount = width * height;
	bool decoded = false;
	const bool bufferTooSmall = width * 3 * height > capacity;
	if (!expectedWidth || width == expectedWidth) {
		if (!((expectedHeight && height != expectedHeight) || !isFalse(unsupported) || bufferTooSmall)) {
			while (decoder.output_scanline < height) {
				rows[0] = pixels + decoder.output_scanline * width * sourceChannels;
				jpeg_read_scanlines(&decoder, rows, 1);
			}
			if (sourceChannels == 1) {
				const u8* sample = &pixels[pixelCount - 1];
				u8* texel = &pixels[pixelCount * 3 - 3];
				for (u32 i = 0; i < pixelCount; ++i) {
					const u8 grey = *sample--;
					texel[0] = grey;
					texel[1] = grey;
					texel[2] = grey;
					texel -= 3;
				}
			}
			*channelCount = 3;
			decoded = true;
		}
	}

	jpeg_finish_decompress(&decoder);
	jpeg_destroy_decompress(&decoder);
	return decoded;
}
