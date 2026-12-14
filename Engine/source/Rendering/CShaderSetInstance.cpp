#include "RenderingFramework.h"
#include "mem.h"

// TODO Would need later a CController only.
// #include "ApplicationFramework.h"

CShaderInstance::CShaderInstance() {
	// Do nothing.
}

CShaderInstance::~CShaderInstance() {
	// Do nothing.
}

//
// ShaderSetInstance
//
void CShaderInstance::setUniformTexture(SHADER type, s32 uniformID, CTextureUsage*	pTextureUsage) {
	SInternalParam* pArray;

	if (type == VERTEX_SHADER) {
		pArray = this->paramArrayUniformVertexShader;
	} else {
		pArray = this->paramArrayUniformPixelShader;
	}

	while (pArray->vertexInfoID != uniformID) {
		pArray++;
	}

	// TODO assert invalid uniform ID

	switch (pArray->dType) {
	case TEX2D:
		pArray->pTexture = pTextureUsage;
		break;
	default:
		klb_assertAlways("Wrong Uniform type setup");
		break;
	}
}

void CShaderInstance::setUniformI(SHADER type, s32 uniformID, GLint* values  ) {
	SInternalParam* pArray;
	klb_assertNull(uniformID != 0xFFFF, "Uniform name not found.");

	if (type == VERTEX_SHADER) {
		pArray = this->paramArrayUniformVertexShader;
	} else {
		pArray = this->paramArrayUniformPixelShader;
	}

	while (pArray->vertexInfoID != uniformID) {
		pArray++;
	}

	// TODO assert invalid uniform ID

	switch (pArray->dType) {
	case VEC1I:
		klb_assert(m_pShaderSet->locationArray[uniformID] != -1,
			"Try to setup a shader uniform parameter not found after shader linking.(See log for shader)");
		pArray->values[0].i = *values;
		break;


	default:
		klb_assertAlways("Wrong Uniform type setup");
		break;
	}
}

void CShaderInstance::setUniformF(SHADER type, s32 uniformID, GLfloat* values) {
	
	// TODO Assert shader type, null pointer
	klb_assertNull(uniformID != 0xFFFF, "Uniform name not found.");

	SInternalParam* pArray;

	if (type == VERTEX_SHADER) {
		pArray = this->paramArrayUniformVertexShader;
	} else {
		pArray = this->paramArrayUniformPixelShader;
	}

	while (pArray->vertexInfoID != uniformID) {
		pArray++;
	}

	s32 size;
	switch (pArray->dType) {
	case VEC1F:			size = 1;	break;
	case VEC2:			size = 2;	break;
	case VEC3:			size = 3;	break;
	case VEC4:			size = 4;	break;
	case MMAT2:			size = 4;	break;
	case MMAT3:			size = 9;	break;
	case MMAT4:			size = 16;	break;
	default:			size = 0;
	}

	// TODO assert invalid uniform ID

	memcpy32(pArray->values, values, sizeof(float)*size); 
}

void CShaderInstance::setConstantifyVertex(s32 vertexID, GLfloat* values) {
	
	// TODO Assert vertexID index, null pointer

	SInternalParam* pArray = this->paramArrayVertexVertexShader;

	while (pArray->vertexInfoID != vertexID) {
		pArray++;
	}

	s32 size;
	switch (pArray->dType) {
	case VEC1F:			size = 1;	break;
	case VEC2:			size = 2;	break;
	case VEC3:			size = 3;	break;
	case VEC4:			size = 4;	break;
	case MMAT2:			size = 4;	break;
	case MMAT3:			size = 9;	break;
	case MMAT4:			size = 16;	break;
	default:			size = 0;
	}
	
	pArray->isConstantifiedOrUniform = true;

	memcpy32(pArray->values, values, sizeof(float)*size);
}

void CShaderInstance::unConstantifyVertex(s32 vertexID) {
	
	// TODO Assert vertexID index

	SInternalParam* pArray = this->paramArrayVertexVertexShader;

	while (pArray->vertexInfoID != vertexID) {
		pArray++;
	}

	pArray->isConstantifiedOrUniform = false;
}
