"""Lee los archivos de texto de Unity: escenas, prefabricados, animaciones, materiales y ajustes.

Regla: todo lo que alguien cambió en el editor sale en el resultado. Solo se callan dos cosas: lo que Unity pone al añadir
el componente (`USUAL`) y lo que no cambia el juego (`NOISE`: identificadores, precálculo de luces, estado del editor).
Una propiedad que no esté en ninguna de las dos listas se muestra, aunque no se conozca.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any

from ..security.secrets import redact

MAX_OBJECTS = 400  # por escena; el total siempre se cuenta
LONG_VALUE = 1200
MAX_VALUES = 60  # por componente

CLASSES = {
    "20": "Cámara", "23": "Malla visible", "33": "Forma 3D", "50": "Física 2D", "54": "Física 3D", "58": "Colisión circular 2D", "60": "Colisión poligonal 2D",
    "61": "Colisión rectangular 2D", "64": "Colisión de malla", "65": "Colisión de caja", "66": "Colisión compuesta 2D", "68": "Colisión de borde 2D", "70": "Colisión de cápsula 2D",
    "81": "Oyente de audio", "82": "Fuente de audio", "95": "Animador", "96": "Estela", "108": "Luz", "111": "Animación", "119": "Proyector", "120": "Línea", "135": "Colisión esférica",
    "136": "Colisión de cápsula", "137": "Malla con huesos", "143": "Control de personaje", "154": "Colisión de terreno", "195": "Agente de navegación",
    "198": "Partículas", "199": "Aspecto de las partículas", "212": "Imagen 2D", "218": "Terreno", "222": "Interfaz", "223": "Lienzo de interfaz", "225": "Grupo de interfaz", "331": "Máscara 2D",
    "328": "Vídeo", "1839735485": "Mapa de casillas", "483693784": "Mapa de casillas visible", "19719996": "Colisión de casillas", "156049354": "Rejilla",
}  # fmt: skip
PLACE = {"4", "224"}
HIDDEN = {"222"}  # Unity lo añade solo y no tiene nada que ajustar

# scripts que trae Unity o sus paquetes habituales: su código no está en el proyecto, pero su nombre dice qué son
KNOWN = {
    "5f7201a12d95ffc409449d95f23cf332": "Text", "fe87c0e1cc204ed48ad3b37840f39efc": "Image", "1344c3c82d62a2a41a3576d8abb8e3ea": "RawImage",
    "4e29b1a8efbd4b44bb3f3716e73f07ff": "Button", "9085046f02f69544eb97fd06b6048fe2": "Toggle", "67db9e8f0e2ae9c40bc1e2b64352a6b4": "Slider",
    "2a4db7a114972834c8e4117be1d82ba3": "Scrollbar", "d199490a83bb2b844b9695cbf13b01ef": "InputField", "1aa08ab6e0800fa44ae55d278d1423e3": "ScrollRect",
    "0d0b652f32a2cc243917e4028fa0f046": "Dropdown", "0cd44c1031e13a943bb63640046fad76": "CanvasScaler", "dc42784cf147c0c48a680349fa168899": "GraphicRaycaster",
    "76c392e42b5098c458856cdf6ecaaaa1": "EventSystem", "4f231c4fb786f3946a6b90b886c48677": "StandaloneInputModule", "01614664b831546d2ae94a42149d80ac": "InputSystemUIInputModule",
    "30649d3a9faa99c48a7b1166b86bf2a0": "HorizontalLayoutGroup", "59f8146938fff824cb5fd77236b75775": "VerticalLayoutGroup", "8a8695521f0d02e499659fee002a26c2": "GridLayoutGroup",
    "3245ec927659c4140ac4f8d17403cc18": "ContentSizeFitter", "306cc8c2b49d7114eaa3623786fc2126": "LayoutElement", "cfabb0440166ab443bba8876756fdfa9": "Shadow",
    "e19747de3f5aca642ab2be37e372fb86": "Outline", "31a19414c41e5ae4aae2af33fee712f6": "Mask", "3312d7739989d2b4e91e6319e9a96d76": "RectMask2D",
    "f4688fdb7df04437aeb418b961361dc5": "TextMeshProUGUI", "9541d86e2fd84c1d9990edf0852d74ab": "TextMeshPro", "2da0c512f12947e489f739169773d7ca": "TMP_InputField",
    "62899f850307741f2a39c98a8b639597": "PlayerInput", "45e653bab7fb20e499bda25e1b646fea": "CinemachineVirtualCamera", "72ece51f2901e7445ab60da3685d6b5f": "CinemachineBrain",
    "073797afb82c5a1438f328866b10b3f0": "Light2D", "a79441f348de89743a2939f4d699eac1": "UniversalAdditionalCameraData", "474bcb49853aa07438625e644c072ee6": "UniversalAdditionalLightData",
}  # fmt: skip
# hasta 2018 iban dentro de una biblioteca y se distinguían por un número calculado a partir de su nombre
OLD_UI = "f70555f144d8491a825f0804e09c671c"
KNOWN_OLD = {
    "708705254": "Text", "-765806418": "Image", "-98529514": "RawImage", "1392445389": "Button", "2109663825": "Toggle", "-113659843": "Slider", "-2061169968": "Scrollbar", "575553740": "InputField",
    "1367256648": "ScrollRect", "853051423": "Dropdown", "1980459831": "CanvasScaler", "1301386320": "GraphicRaycaster", "-405508275": "HorizontalLayoutGroup", "1297475563": "VerticalLayoutGroup",
    "-2095666955": "GridLayoutGroup", "1741964061": "ContentSizeFitter", "1679637790": "LayoutElement", "1573420865": "Shadow", "-900027084": "Outline", "-1200242548": "Mask", "-146154839": "RectMask2D",
    "-1184210157": "ToggleGroup", "-1254083943": "AspectRatioFitter", "-619905303": "EventSystem", "1077351063": "StandaloneInputModule", "-1862395651": "EventTrigger",
}  # fmt: skip
BUILTIN = {
    "10202": "Cubo", "10206": "Cilindro", "10207": "Esfera", "10208": "Cápsula", "10209": "Plano", "10210": "Cuadrado", "10303": "Default-Material", "10306": "Default-Particle",
    "10308": "Default-ParticleSystem", "10754": "Sprites-Default", "10102": "Arial", "10304": "Default-Skybox", "10758": "Default-Line", "10901": "Checkmark", "10905": "UISprite",
    "10907": "Background", "10911": "InputFieldBackground", "10913": "Knob", "10915": "DropdownArrow", "10917": "UIMask", "46": "Standard", "45": "Standard (Specular setup)", "47": "Autodesk Interactive",
    "10753": "Sprites/Default", "10755": "Legacy Shaders/Diffuse Fast", "10770": "UI/Default", "10101": "GUI/Text Shader", "30": "Legacy Shaders/Transparent/Diffuse", "7": "Legacy Shaders/Diffuse",
    "106": "Skybox/Procedural", "104": "Skybox/6 Sided", "200": "Legacy Shaders/Particles/Additive", "203": "Legacy Shaders/Particles/Alpha Blended", "211": "Particles/Standard Unlit", "210": "Particles/Standard Surface",
}  # fmt: skip

NOISE = re.compile(
    r"^(?:m_ObjectHideFlags|m_CorrespondingSourceObject|m_Prefab\w*|serializedVersion|m_GameObject|m_Editor\w+|m_Script|m_Name|m_Children|m_Father|m_RootOrder|m_LocalRotation"
    r"|m_ConstrainProportionsScale|m_LightmapParameters|m_ScaleInLightmap|m_StitchLightmapSeams|m_SelectedEditorRenderState|m_MinimumChartSize|m_AutoUV\w+|m_IgnoreNormalsForChartDetection"
    r"|m_ImportantGI|m_PreserveUVs|m_ReceiveGI|m_GlobalIlluminationMeshLod|m_StaticBatch\w+|m_StaticShadowCaster|m_RayTrac\w+|m_RayTracing\w+|m_ProbeAnchor|m_LightProbe\w+|m_ReflectionProbeUsage|m_DynamicOccludee"
    r"|m_MotionVectors|m_RenderingLayerMask|m_RendererPriority|m_AdditionalVertexStreams|m_AdditionalShaderChannelsFlag|m_SpriteTilingProperty|m_WasSpriteAssigned|m_SortingLayer"
    r"|m_projectionMatrixMode|m_FOVAxisMode|m_SensorSize|m_LensShift|m_FocalLength|m_GateFitMode|m_Iso|m_ShutterSpeed|m_Aperture|m_FocusDistance|m_BladeCount|m_Curvature|m_BarrelClipping|m_Anamorphism"
    r"|m_TargetEye|m_StereoConvergence|m_StereoSeparation|m_StereoTargetEye|m_ForceIntoRT|m_SortingBucketNormalizedSize|m_PresetInfoIsWorld|m_TargetAssemblyTypeName|m_WarningMessage|m_CullingMatrixOverride"
    r"|m_CullTransparentMesh|m_ShowDebugText|m_ShowCameraFrustum|m_VertexStreams|m_UseCustomVertexStreams|m_TrailVertexStreams|m_UseCustomTrailVertexStreams|m_ApplyActiveColorSpace|m_MeshLodSelectionBias|m_ForceMeshLod"
    r"|m_MaskInteractionOld|randomSeed|m_Version|m_InertiaRotation|m_InertiaTensor|m_CenterOfMass|references)$"
)

ZERO2, ZERO3, ONE3, ZERO4, WHITE = "(0, 0)", "(0, 0, 0)", "(1, 1, 1)", "(0, 0, 0, 0)", "(1, 1, 1, 1)"
ALL = "4294967295"
COLLIDER = {
    "m_IsTrigger": "0", "m_Density": "1", "m_UsedByEffector": "0", "m_UsedByComposite": "0", "m_CompositeOperation": "0", "m_CompositeOrder": "0", "m_Offset": ZERO2, "m_Center": ZERO3, "m_AutoTiling": "0",
    "m_EdgeRadius": "0", "m_ProvidesContacts": "0", "m_LayerOverridePriority": "0", "m_IncludeLayers.m_Bits": "0", "m_ExcludeLayers.m_Bits": "0", "m_ForceSendLayers.m_Bits": ALL, "m_ForceReceiveLayers.m_Bits": ALL,
    "m_ContactCaptureLayers.m_Bits": ALL, "m_CallbackLayers.m_Bits": ALL, "m_Convex": "0", "m_CookingOptions": "30", "m_SmoothSphereCollisions": "0",
}  # fmt: skip
BODY = {
    "m_BodyType": "0", "m_Simulated": "1", "m_UseFullKinematicContacts": "0", "m_UseAutoMass": "0", "m_Mass": "1", "m_LinearDrag": "0", "m_LinearDamping": "0", "m_Drag": "0", "m_AngularDrag": "0.05",
    "m_AngularDamping": "0.05", "m_GravityScale": "1", "m_Interpolate": "0", "m_SleepingMode": "1", "m_CollisionDetection": "0", "m_Constraints": "0", "m_UseGravity": "1", "m_IsKinematic": "0",
    "m_IncludeLayers.m_Bits": "0", "m_ExcludeLayers.m_Bits": "0", "m_ImplicitCom": "1", "m_ImplicitTensor": "1",
}  # fmt: skip
RENDERER = {"m_CastShadows": "1", "m_ReceiveShadows": "1", "m_SortingLayerID": "0", "m_SortingOrder": "0", "m_MaskInteraction": "0"}
GRAPHIC = {"m_Color": WHITE, "m_RaycastTarget": "1", "m_RaycastPadding": ZERO4, "m_Maskable": "1"}
SELECTABLE = {
    "m_Navigation.m_Mode": "3", "m_Navigation.m_WrapAround": "0", "m_Transition": "1", "m_Colors.m_NormalColor": WHITE, "m_Colors.m_HighlightedColor": "(0.9607843, 0.9607843, 0.9607843, 1)",
    "m_Colors.m_PressedColor": "(0.78431374, 0.78431374, 0.78431374, 1)", "m_Colors.m_SelectedColor": "(0.9607843, 0.9607843, 0.9607843, 1)", "m_Colors.m_DisabledColor": "(0.78431374, 0.78431374, 0.78431374, 0.5019608)",
    "m_Colors.m_ColorMultiplier": "1", "m_Colors.m_FadeDuration": "0.1", "m_AnimationTriggers.m_NormalTrigger": "Normal", "m_AnimationTriggers.m_HighlightedTrigger": "Highlighted",
    "m_AnimationTriggers.m_PressedTrigger": "Pressed", "m_AnimationTriggers.m_SelectedTrigger": "Selected", "m_AnimationTriggers.m_DisabledTrigger": "Disabled", "m_Interactable": "1",
}  # fmt: skip
# lo que Unity pone al añadir cada componente: si nadie lo tocó, no se repite
USUAL: dict[str, dict[str, str]] = {
    "4": {"m_LocalPosition": ZERO3, "m_LocalEulerAnglesHint": ZERO3, "m_LocalScale": ONE3},
    "224": {"m_LocalPosition": ZERO3, "m_LocalEulerAnglesHint": ZERO3, "m_LocalScale": ONE3, "m_AnchoredPosition": ZERO2, "m_Pivot": "(0.5, 0.5)"},
    "20": {
        "near clip plane": "0.3", "far clip plane": "1000", "field of view": "60", "orthographic": "0", "orthographic size": "5", "m_Depth": "0", "m_CullingMask.m_Bits": ALL, "m_RenderingPath": "-1",
        "m_TargetDisplay": "0", "m_HDR": "1", "m_AllowMSAA": "1", "m_AllowDynamicResolution": "0", "m_OcclusionCulling": "1", "m_NormalizedViewPortRect": "(0, 0, 1, 1)",
    },
    "50": BODY, "54": BODY, "111": {"m_WrapMode": "0", "m_PlayAutomatically": "1", "m_AnimatePhysics": "0", "m_CullingType": "0", "m_UpdateMode": "0"},
    **dict.fromkeys(("58", "60", "61", "64", "65", "66", "68", "70", "135", "136"), COLLIDER),
    "23": RENDERER, "137": RENDERER,
    "212": {**RENDERER, "m_CastShadows": "0", "m_ReceiveShadows": "0", "m_Color": WHITE, "m_FlipX": "0", "m_FlipY": "0", "m_DrawMode": "0", "m_AdaptiveModeThreshold": "0.5", "m_SpriteTileMode": "0", "m_SpriteSortPoint": "0", "m_Materials": "[Sprites-Default de Unity]"},
    "82": {
        "m_PlayOnAwake": "1", "m_Volume": "1", "m_Pitch": "1", "Loop": "0", "Mute": "0", "Spatialize": "0", "SpatializePostEffects": "0", "Priority": "128", "DopplerLevel": "1", "MinDistance": "1", "MaxDistance": "500",
        "Pan2D": "0", "rolloffMode": "0", "BypassEffects": "0", "BypassListenerEffects": "0", "BypassReverbZones": "0", "rolloffCustomCurve": "curva 0:1, 1:0", "panLevelCustomCurve": "curva 0:0",
        "spreadCustomCurve": "curva 0:0", "reverbZoneMixCustomCurve": "curva 0:1",
    },
    "95": {
        "m_CullingMode": "0", "m_UpdateMode": "0", "m_ApplyRootMotion": "0", "m_LinearVelocityBlending": "0", "m_StabilizeFeet": "0", "m_AnimatePhysics": "0", "m_HasTransformHierarchy": "1",
        "m_AllowConstantClipSamplingOptimization": "1", "m_KeepAnimatorStateOnDisable": "0", "m_KeepAnimatorControllerStateOnDisable": "0", "m_WriteDefaultValuesOnDisable": "0",
    },
    "108": {
        "m_Color": WHITE, "m_Intensity": "1", "m_Range": "10", "m_SpotAngle": "30", "m_InnerSpotAngle": "21.80208", "m_CookieSize": "10", "m_CookieSize2D": "(10, 10)", "m_Shadows.m_Type": "0", "m_Shadows.m_Resolution": "-1", "m_Shadows.m_CustomResolution": "-1",
        "m_Shadows.m_Strength": "1", "m_Shadows.m_Bias": "0.05", "m_Shadows.m_NormalBias": "0.4", "m_Shadows.m_NearPlane": "0.2", "m_Shadows.m_UseCullingMatrixOverride": "0", "m_DrawHalo": "0", "m_RenderMode": "0", "m_CullingMask.m_Bits": ALL,
        "m_Lightmapping": "4", "m_LightShadowCasterMode": "0", "m_AreaSize": "(1, 1)", "m_BounceIntensity": "1", "m_ColorTemperature": "6570", "m_UseColorTemperature": "0", "m_BoundingSphereOverride": ZERO4,
        "m_UseBoundingSphereOverride": "0", "m_UseViewFrustumForShadowCasterCull": "1", "m_ForceVisible": "0", "m_ShadowRadius": "0", "m_ShadowAngle": "0", "m_LightUnit": "1", "m_LuxAtDistance": "1", "m_EnableSpotReflector": "1", "m_ShapeRadius": "0.025",
    },
    "198": {
        "lengthInSec": "5", "simulationSpeed": "1", "stopAction": "0", "cullingMode": "0", "ringBufferMode": "0", "ringBufferLoopRange": "(0, 1)", "emitterVelocityMode": "0", "looping": "1", "prewarm": "0", "playOnAwake": "1",
        "useUnscaledTime": "0", "autoRandomSeed": "1", "useRigidbodyForVelocity": "1", "startDelay": "0", "moveWithTransform": "0", "scalingMode": "1", "InitialModule.startLifetime": "5", "InitialModule.startSpeed": "5",
        "InitialModule.startColor": WHITE, "InitialModule.startSize": "1", "InitialModule.startSizeY": "1", "InitialModule.startSizeZ": "1", "InitialModule.startRotationX": "0", "InitialModule.startRotationY": "0",
        "InitialModule.startRotation": "0", "InitialModule.randomizeRotationDirection": "0", "InitialModule.gravitySource": "0", "InitialModule.maxNumParticles": "1000", "InitialModule.customEmitterVelocity": ZERO3,
        "InitialModule.size3D": "0", "InitialModule.rotation3D": "0", "InitialModule.gravityModifier": "0", "EmissionModule.rateOverTime": "10", "EmissionModule.rateOverDistance": "0", "EmissionModule.m_BurstCount": "0",
        "ShapeModule.type": "4", "ShapeModule.angle": "25", "ShapeModule.length": "5", "ShapeModule.boxThickness": ZERO3, "ShapeModule.radiusThickness": "1", "ShapeModule.donutRadius": "0.2", "ShapeModule.m_Position": ZERO3,
        "ShapeModule.m_Rotation": ZERO3, "ShapeModule.m_Scale": ONE3, "ShapeModule.placementMode": "0", "ShapeModule.m_MeshMaterialIndex": "0", "ShapeModule.m_MeshNormalOffset": "0", "ShapeModule.m_MeshSpawn.mode": "0",
        "ShapeModule.m_MeshSpawn.spread": "0", "ShapeModule.m_MeshSpawn.speed": "1", "ShapeModule.m_UseMeshMaterialIndex": "0", "ShapeModule.m_UseMeshColors": "1", "ShapeModule.alignToDirection": "0",
        "ShapeModule.m_TextureClipChannel": "3", "ShapeModule.m_TextureClipThreshold": "0", "ShapeModule.m_TextureUVChannel": "0", "ShapeModule.m_TextureColorAffectsParticles": "1", "ShapeModule.m_TextureAlphaAffectsParticles": "1",
        "ShapeModule.m_TextureBilinearFiltering": "0", "ShapeModule.randomDirectionAmount": "0", "ShapeModule.sphericalDirectionAmount": "0", "ShapeModule.randomPositionAmount": "0", "ShapeModule.radius.value": "1",
        "ShapeModule.radius.mode": "0", "ShapeModule.radius.spread": "0", "ShapeModule.radius.speed": "1", "ShapeModule.arc.value": "360", "ShapeModule.arc.mode": "0", "ShapeModule.arc.spread": "0", "ShapeModule.arc.speed": "1",
        "SizeModule.y": "curva 0:1, 1:1", "SizeModule.z": "curva 0:1, 1:1", "SizeModule.separateAxes": "0",
    },
    "199": {
        **RENDERER, "m_CastShadows": "0", "m_ReceiveShadows": "0", "m_RenderMode": "0", "m_MeshDistribution": "0", "m_SortMode": "0", "m_MinParticleSize": "0", "m_MaxParticleSize": "0.5", "m_CameraVelocityScale": "0", "m_VelocityScale": "0",
        "m_LengthScale": "2", "m_SortingFudge": "0", "m_NormalDirection": "1", "m_ShadowBias": "0", "m_RenderAlignment": "0", "m_Pivot": ZERO3, "m_Flip": ZERO3, "m_EnableGPUInstancing": "1", "m_AllowRoll": "1",
        "m_FreeformStretching": "0", "m_RotateWithStretchDirection": "1", "m_MeshWeighting": "1", "m_MeshWeighting1": "1", "m_MeshWeighting2": "1", "m_MeshWeighting3": "1",
    },
    "223": {
        "m_RenderMode": "0", "m_PlaneDistance": "100", "m_PixelPerfect": "0", "m_ReceivesEvents": "1", "m_OverrideSorting": "0", "m_OverridePixelPerfect": "0", "m_VertexColorAlwaysGammaSpace": "0",
        "m_UpdateRectTransformForStandalone": "0", "m_SortingLayerID": "0", "m_SortingOrder": "0", "m_TargetDisplay": "0",
    },
    "225": {"m_Alpha": "1", "m_Interactable": "1", "m_BlocksRaycasts": "1", "m_IgnoreParentGroups": "0"},
    "Text": {
        **GRAPHIC, "m_FontData.m_FontStyle": "0", "m_FontData.m_BestFit": "0", "m_FontData.m_AlignByGeometry": "0", "m_FontData.m_RichText": "1", "m_FontData.m_HorizontalOverflow": "0", "m_FontData.m_VerticalOverflow": "0", "m_FontData.m_LineSpacing": "1",
    },
    "Image": {
        **GRAPHIC, "m_Type": "0", "m_PreserveAspect": "0", "m_FillCenter": "1", "m_FillMethod": "4", "m_FillAmount": "1", "m_FillClockwise": "1", "m_FillOrigin": "0", "m_UseSpriteMesh": "0", "m_PixelsPerUnitMultiplier": "1",
    },
    "RawImage": {**GRAPHIC, "m_UVRect": "(0, 0, 1, 1)"},
    **dict.fromkeys(("Button", "Toggle", "Slider", "Scrollbar", "InputField", "Dropdown", "TMP_InputField"), SELECTABLE),
    "CanvasScaler": {
        "m_UiScaleMode": "0", "m_ReferencePixelsPerUnit": "100", "m_ScaleFactor": "1", "m_ReferenceResolution": "(800, 600)", "m_ScreenMatchMode": "0", "m_MatchWidthOrHeight": "0", "m_PhysicalUnit": "3",
        "m_FallbackScreenDPI": "96", "m_DefaultSpriteDPI": "96", "m_DynamicPixelsPerUnit": "1",
    },
    "GraphicRaycaster": {"m_IgnoreReversedGraphics": "1", "m_BlockingObjects": "0", "m_BlockingMask.m_Bits": ALL},
    "EventSystem": {"m_sendNavigationEvents": "1", "m_DragThreshold": "10"},
    "StandaloneInputModule": {
        "m_SendPointerHoverToParent": "1", "m_HorizontalAxis": "Horizontal", "m_VerticalAxis": "Vertical", "m_SubmitButton": "Submit", "m_CancelButton": "Cancel", "m_InputActionsPerSecond": "10", "m_RepeatDelay": "0.5", "m_ForceModuleActive": "0",
    },
}  # fmt: skip
TMP_ONLY = re.compile(
    r"^m_(?:text|fontAsset|fontColor|fontSize|fontStyle|enableAutoSizing|fontSizeMin|fontSizeMax|HorizontalAlignment|VerticalAlignment|textAlignment|enableWordWrapping|TextWrappingMode|overflowMode|characterSpacing|lineSpacing|margin|Enabled)$"
)
USUAL["TextMeshPro"] = USUAL["TextMeshProUGUI"] = {
    "m_fontColor": WHITE, "m_fontStyle": "0", "m_enableAutoSizing": "0", "m_HorizontalAlignment": "1", "m_VerticalAlignment": "256", "m_textAlignment": "65535", "m_enableWordWrapping": "1", "m_TextWrappingMode": "1",
    "m_overflowMode": "0", "m_characterSpacing": "0", "m_lineSpacing": "0", "m_margin": ZERO4,
}  # fmt: skip

NAMES = {
    "m_LocalPosition": "posición", "m_LocalEulerAnglesHint": "giro", "m_LocalScale": "escala", "m_AnchoredPosition": "posición en pantalla", "m_SizeDelta": "tamaño", "m_AnchorMin": "ancla mínima",
    "m_AnchorMax": "ancla máxima", "m_Pivot": "pivote", "m_Size": "tamaño", "m_Radius": "radio", "m_Height": "altura", "m_Center": "centro", "m_Offset": "desplazamiento", "m_IsTrigger": "solo detecta", "m_Mass": "masa",
    "m_GravityScale": "gravedad", "m_LinearDrag": "freno", "m_LinearDamping": "freno", "m_Drag": "freno", "m_AngularDrag": "freno de giro", "m_AngularDamping": "freno de giro", "m_UseGravity": "usa gravedad",
    "m_IsKinematic": "cinemático", "m_BodyType": "tipo de cuerpo", "m_Constraints": "ejes bloqueados", "orthographic": "ortográfica", "orthographic size": "tamaño de vista", "field of view": "campo de visión",
    "m_BackGroundColor": "fondo", "m_Color": "color", "m_Sprite": "imagen", "m_SortingLayerID": "capa de dibujo", "m_SortingOrder": "orden de dibujo", "m_Intensity": "intensidad", "m_Volume": "volumen", "m_audioClip": "sonido", "Loop": "en bucle",
    "m_Mesh": "malla", "m_Controller": "animaciones", "m_Material": "material", "m_Materials": "materiales", "m_Enabled": "activado", "m_Text": "texto", "m_text": "texto", "m_FontData.m_Font": "letra",
    "m_FontData.m_FontSize": "tamaño de letra", "m_FontData.m_FontStyle": "estilo de letra", "m_FontData.m_Alignment": "alineación", "m_PlayOnAwake": "suena al empezar",
}  # fmt: skip
ENUMS: dict[str, tuple[str, ...]] = {
    "m_BodyType": ("Dynamic", "Kinematic", "Static"), "m_Interpolate": ("None", "Interpolate", "Extrapolate"), "m_ClearFlags": ("", "Skybox", "color sólido", "solo profundidad", "nada"),
    "m_FontData.m_FontStyle": ("Normal", "Bold", "Italic", "BoldAndItalic"), "m_FontData.m_HorizontalOverflow": ("Wrap", "Overflow"), "m_FontData.m_VerticalOverflow": ("Truncate", "Overflow"),
    "m_FontData.m_Alignment": ("UpperLeft", "UpperCenter", "UpperRight", "MiddleLeft", "MiddleCenter", "MiddleRight", "LowerLeft", "LowerCenter", "LowerRight"),
    "m_UiScaleMode": ("Constant Pixel Size", "Scale With Screen Size", "Constant Physical Size"), "m_ScreenMatchMode": ("Match Width Or Height", "Expand", "Shrink"),
    "223:m_RenderMode": ("Screen Space - Overlay", "Screen Space - Camera", "World Space"), "Image:m_Type": ("Simple", "Sliced", "Tiled", "Filled"), "108:m_Type": ("Spot", "Directional", "Point", "Area"),
    "m_Shadows.m_Type": ("sin sombras", "duras", "suaves"), "m_DrawMode": ("Simple", "Sliced", "Tiled"), "m_Direction": ("X", "Y", "Z"), "70:m_Direction": ("Vertical", "Horizontal"),
    "50:m_CollisionDetection": ("Discrete", "Continuous"), "54:m_CollisionDetection": ("Discrete", "Continuous", "ContinuousDynamic", "ContinuousSpeculative"),
    "ShapeModule.type": ("Sphere", "SphereShell", "Hemisphere", "HemisphereShell", "Cone", "Box", "Mesh", "ConeShell", "ConeVolume", "ConeVolumeShell", "Circle", "CircleEdge", "SingleSidedEdge", "MeshRenderer", "SkinnedMeshRenderer", "BoxShell", "BoxEdge", "Donut", "Rectangle", "Sprite", "SpriteRenderer"),
    "199:m_RenderMode": ("Billboard", "Stretch", "HorizontalBillboard", "VerticalBillboard", "Mesh", "None"), "moveWithTransform": ("Local", "World", "Custom"),
}  # fmt: skip
ENVIRONMENT = {
    "m_Fog": "0", "m_FogColor": "(0.5, 0.5, 0.5, 1)", "m_FogMode": "3", "m_FogDensity": "0.01", "m_LinearFogStart": "0", "m_LinearFogEnd": "300", "m_AmbientIntensity": "1",
    "m_AmbientSkyColor": "(0.212, 0.227, 0.259, 1)", "m_AmbientEquatorColor": "(0.114, 0.125, 0.133, 1)", "m_AmbientGroundColor": "(0.047, 0.043, 0.035, 1)", "m_SubtractiveShadowColor": "(0.42, 0.478, 0.627, 1)",
    "m_HaloStrength": "0.5", "m_FlareStrength": "1", "m_FlareFadeSpeed": "3", "m_DefaultReflectionMode": "0", "m_DefaultReflectionResolution": "128", "m_ReflectionBounces": "1", "m_ReflectionIntensity": "1",
    "m_UseRadianceAmbientProbe": "0", "m_IndirectSpecularColor": "", "m_SpotCookie": "",
}  # fmt: skip
EMPTY = "vacío"


# --- YAML de Unity ---


def _scalar(v: str) -> Any:
    v = v.strip()
    if v[:1] == "{" and v[-1:] == "}":
        out: dict[str, Any] = {}
        for part in re.split(r",\s*(?=[\w ]+:)", v[1:-1]):
            k, _, x = part.partition(":")
            if k.strip():
                out[k.strip()] = _scalar(x)
        return out
    if v[:1] == "[" and v[-1:] == "]":
        return [_scalar(x) for x in v[1:-1].split(",") if x.strip()]
    if len(v) > 1 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    if len(v) > 1 and v[0] == v[-1] == '"':
        named = {"n": "\n", "t": "\t", "r": "", "0": "", "e": ""}
        rx = r"\\(?:x([0-9A-Fa-f]{2})|u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|(.))"
        return re.sub(rx, lambda m: chr(int(h, 16)) if (h := m[1] or m[2] or m[3]) else named.get(m[4], m[4]), v[1:-1])
    return re.sub(r"^-0(?:\.0+)?$", "0", v)


KEY = re.compile(r"(?:- )*[^\s:'\"{\[][^:'\"{]*:(?: |$)|- |-$")


def _fold(a: str, b: list[str]) -> str:
    """Une un valor partido en varias líneas: una línea en blanco es un salto; las demás, un espacio."""
    blank = 0
    for x in b:
        if not x.strip():
            blank += 1
        else:
            a += ("\n" * blank if blank else " ") + x.strip()
            blank = 0
    return a


def _open(v: str) -> bool:
    """¿El valor sigue en la línea siguiente? Solo ocurre con llaves o comillas sin cerrar."""
    if v[:1] == "{":
        return v.count("{") > v.count("}")
    if v[:1] == "'":
        return len(v) == 1 or (len(v) - len(v.rstrip("'"))) % 2 == (1 if v.strip("'") == "" else 0)
    if v[:1] == '"':
        return len(v) == 1 or re.search(r'(?<!\\)(?:\\\\)*"$', v[1:]) is None
    return False


def fields(block: str) -> dict[str, Any]:
    """Propiedades de un objeto: lo que cuelga de su primera línea, que es el nombre de la clase."""
    found = parse(block)
    first = next(iter(found.values()), None) if isinstance(found, dict) else None
    return first if isinstance(first, dict) else {}


def parse(body: str) -> Any:
    """Entiende la parte de YAML que escribe Unity. Las listas pueden ir a la misma altura que su clave."""
    raw = body.split("\n")
    lines: list[tuple[int, str]] = []
    i = 0
    while i < len(raw):
        ln = raw[i].rstrip("\r")
        i += 1
        if not ln.strip():
            continue
        text = ln.lstrip()
        head = re.match(r"((?:- )*(?:[^\s:'\"{\[][^:'\"{]*:(?: |$))?)(.*)$", text)
        value = head[2] if head else ""
        if _open(value):
            rest = []
            while i < len(raw):
                rest.append(raw[i])
                i += 1
                if not _open(_fold(value, rest)) and rest[-1].strip():
                    break
            text = (head[1] if head else "") + _fold(value, rest)
        elif not KEY.match(text) and lines:  # un texto largo sin comillas continúa aquí
            lines[-1] = (lines[-1][0], f"{lines[-1][1]} {text}")
            continue
        lines.append((len(ln) - len(ln.lstrip()), text))
    return _node(lines, 0, lines[0][0])[0] if lines else {}


def _node(lines: list[tuple[int, str]], i: int, indent: int) -> tuple[Any, int]:
    if lines[i][1][:2] in {"- ", "-"}:
        items: list[Any] = []
        while i < len(lines) and lines[i][0] == indent and lines[i][1][:2] in {"- ", "-"}:
            rest = lines[i][1][2:]
            if re.match(r"- |[^\s:'\"{\[][^:'\"{]*:(?: |$)", rest):
                lines[i] = (indent + 2, rest)
                item, i = _node(lines, i, indent + 2)
                items.append(item)
            else:
                items.append(_scalar(rest))
                i += 1
        return items, i
    out: dict[str, Any] = {}
    while i < len(lines) and lines[i][0] == indent and lines[i][1][:2] != "- ":
        key, _, value = lines[i][1].partition(":")
        i += 1
        if value.strip():
            out[key] = _scalar(value)
        elif i < len(lines) and (lines[i][0] > indent or (lines[i][0] == indent and lines[i][1][:2] in {"- ", "-"})):
            out[key], i = _node(lines, i, lines[i][0])
        else:
            out[key] = ""
        while i < len(lines) and lines[i][0] > indent:  # restos que no se entienden
            i += 1
    return out, i


# --- valores legibles ---


def clean(value: str, limit: int = LONG_VALUE) -> str:
    text = redact(value.strip(" ").replace("\n", "\\n"))[0]
    return text if len(text) <= limit else f"{text[:80]}… ({len(text)} caracteres, mira el original)"


def shown(path: str) -> str:
    if path in NAMES:
        return NAMES[path]
    return ".".join(p[2:3].lower() + p[3:] if p.startswith("m_") else p for p in path.replace(".m_Bits", "").split("."))


def _curve(d: dict[str, Any]) -> str:
    points = d.get("m_Curve") or []
    return "curva " + ", ".join(f"{k.get('time')}:{_plain(k.get('value'))}" for k in points if isinstance(k, dict))


def _plain(v: Any) -> str:
    return "(" + ", ".join(str(x) for x in v.values()) + ")" if isinstance(v, dict) else str(v)


def _times(curve: str, factor: str) -> str:
    return curve + (f" × {factor}" if factor != "1" else "")


def _range(d: dict[str, Any]) -> str:
    """Valor de una partícula: fijo, entre dos números o según una curva."""
    mode, high, low = d.get("minMaxState", "0"), str(d.get("scalar", "0")), str(d.get("minScalar", "0"))
    if mode == "3":
        return f"entre {low} y {high}"
    if mode == "1":
        return _times(_curve(d.get("maxCurve", {})), high)
    if mode == "2":
        return f"entre {_curve(d.get('minCurve', {}))} y {_times(_curve(d.get('maxCurve', {})), high)}"
    return high


def _colors(g: dict[str, Any]) -> str:
    n, a = int(g.get("m_NumColorKeys", 2)), int(g.get("m_NumAlphaKeys", 2))

    def at(t: Any) -> str:
        return f"{int(t) / 65535:.3g}"

    keys = [f"{at(g.get(f'ctime{i}', 0))}:{_plain({k: v for k, v in g.get(f'key{i}', {}).items() if k != 'a'})}" for i in range(n)]
    alphas = [f"{at(g.get(f'atime{i}', 0))}:{g.get(f'key{i}', {}).get('a', '1')}" for i in range(a)]
    return f"degradado color {', '.join(keys)}; opacidad {', '.join(alphas)}".replace("; ", " / ")


def _color_range(d: dict[str, Any]) -> str:
    mode, low, high = d.get("minMaxState", "0"), d.get("minColor", {}), d.get("maxColor", {})
    if mode == "2":
        return f"entre {_plain(low)} y {_plain(high)}"
    if mode == "1":
        return _colors(d.get("maxGradient", {}))
    if mode in {"3", "4"}:
        return (
            f"{'entre ' + _colors(d.get('minGradient', {})) + ' y ' if mode == '3' else 'al azar de '}{_colors(d.get('maxGradient', {}))}"
        )
    return _plain(high)


Ref = Callable[[dict[str, Any]], str]


class Describer:
    """Convierte las propiedades de un componente en pares «nombre: valor», sin lo que Unity pone solo."""

    def __init__(self, ref: Ref, layers: Callable[[str], str] = str):
        self.ref, self.layers = ref, layers

    def text(self, v: Any, own: bool = False) -> str | None:
        """Valor en una línea, o None si es un grupo que hay que recorrer."""
        if isinstance(v, str):
            return v
        if isinstance(v, list):
            return "[" + ", ".join(self.text(x, True) or self._inline(x) for x in v) + "]"
        if "fileID" in v:
            return self.ref(v) or (EMPTY if own else "")
        if "minMaxState" in v:
            return _color_range(v) if "maxColor" in v or "maxGradient" in v else _range(v)
        if "m_Curve" in v:
            return _curve(v)
        if "m_NumColorKeys" in v:
            return _colors(v)
        plain = {k: x for k, x in v.items() if k != "serializedVersion"}
        if (
            plain
            and set(plain) <= {"x", "y", "z", "w", "r", "g", "b", "a", "width", "height"}
            and all(isinstance(x, str) for x in plain.values())
        ):
            return _plain(plain)
        if set(plain) == {"m_Bits"}:
            return self.layers(str(plain["m_Bits"])) if own else None
        return None

    def _inline(self, v: Any) -> str:
        if not isinstance(v, dict):
            return str(v)
        return "{" + ", ".join(f"{k} = {self.text(x, True) or self._inline(x)}" for k, x in v.items() if k != "serializedVersion") + "}"

    def walk(
        self, data: dict[str, Any], usual: dict[str, str], own: bool = False, prefix: str = "", kind: str = ""
    ) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for k, v in data.items():
            if NOISE.match(k) and not (own and not k.startswith("m_")):
                continue
            path = prefix + k
            if isinstance(v, dict) and "m_PersistentCalls" in v:
                continue  # los sucesos se cuentan aparte, como conexiones
            if isinstance(v, dict) and v.get("enabled") == "0":
                continue  # módulo de partículas apagado
            value = self.text(v, own)
            if value is None:
                out += self.walk(v, usual, own, path + ".", kind)  # type: ignore[arg-type]
                continue
            if k == "enabled" and prefix:
                value = "1" if prefix[:-1] not in {"InitialModule", "EmissionModule", "ShapeModule"} else ""
            if own and prefix == "" and value == "":
                value = EMPTY if not k.startswith("m_") else ""
            if value in {"", "[]"} and not own:
                continue
            if usual.get(path) == value or (path == "m_Enabled" and value == "1") or value == "":
                continue
            if path.endswith("m_Bits"):
                value = self.layers(value)
            if names := ENUMS.get(f"{kind}:{path}") or ENUMS.get(path):
                value += f" ({names[int(value)]})" if value.isdigit() and int(value) < len(names) and names[int(value)] else ""
            out.append((path, clean(value)))
        return out


def constraints(kind: str, value: str) -> str:
    """Qué movimientos quedan bloqueados: Unity lo guarda como suma de potencias de dos."""
    bits = ((1, "posición X"), (2, "posición Y"), (4, "giro")) if kind == "50" else ((2, "posición X"), (4, "posición Y"), (8, "posición Z"), (16, "giro X"), (32, "giro Y"), (64, "giro Z"))  # fmt: skip
    return f"{value} ({', '.join(name for b, name in bits if int(value) & b)})" if value.isdigit() else value


def euler(q: dict[str, Any]) -> str:
    """Giro en grados, en el orden que usa el inspector de Unity."""
    x, y, z, w = (float(q.get(k, 0)) for k in "xyzw")
    s = max(-1.0, min(1.0, 2 * (w * x - y * z)))
    ax = math.asin(s)
    ay = math.atan2(2 * (w * y + x * z), 1 - 2 * (x * x + y * y))
    az = math.atan2(2 * (w * z + x * y), 1 - 2 * (x * x + z * z))
    return (
        "("
        + ", ".join(f"{math.degrees(a):.4g}".replace("-0", "0") if abs(a) < 1e-6 else f"{math.degrees(a):.4g}" for a in (ax, ay, az))
        + ")"
    )


# --- escenas ---

HEAD = re.compile(r"--- !u!(\d+) &(-?\d+)( stripped)?")


def scene(path: str, text: str, layer: Callable[[str], str]) -> dict[str, Any]:
    """`layer` se resuelve al final: los nombres de las capas están en otro archivo."""
    objects: dict[str, dict[str, Any]] = {}
    kinds: dict[str, tuple[str, str, str, int]] = {}  # fileID → clase, objeto, texto, línea
    stripped: dict[str, str] = {}  # pieza de una copia → la copia
    roots: list[str] = []
    line = 1
    settings: list[dict[str, str]] = []
    for b in re.split(r"(?m)^(?=--- !u!)", text):
        if m := HEAD.match(b):
            cls, fid = m[1], m[2]
            if m[3]:
                if g := re.search(r"m_Prefab(?:Instance|Internal): \{fileID: (-?\d+)\}", b):
                    stripped[fid] = g[1]
            elif cls == "1":
                d = parse(b.split("\n", 2)[2]) if b.count("\n") > 1 else {}
                objects[fid] = {
                    "name": clean(str(d.get("m_Name", "")), 120), "line": line, "parts": [], "scripts": [], "values": {},
                    **({"tag": clean(str(d["m_TagString"]), 120)} if d.get("m_TagString", "Untagged") not in {"Untagged", ""} else {}),
                    **({"layer": d["m_Layer"]} if d.get("m_Layer", "0") != "0" else {}), **({"hidden": True} if d.get("m_IsActive") == "0" else {}),
                }  # fmt: skip
            elif cls == "1001":
                src = re.search(r"m_(?:Source|Parent)Prefab: \{fileID: -?\d+, guid: ([0-9a-f]{32})", b)
                if src:  # sin origen es la ficha del propio prefabricado en Unity antiguo, no un objeto
                    n = re.search(r"propertyPath: m_Name\s*\n\s*value: (.*)", b)
                    objects[fid] = {
                        "name": clean(n[1], 120) if n else "",
                        "line": line,
                        "parts": [],
                        "scripts": [],
                        "values": {},
                        "prefab": src[1],
                    }
                    kinds[fid] = (cls, fid, b, line)
            elif g := re.search(r"m_GameObject: \{fileID: (-?\d+)\}", b):
                kinds[fid] = (cls, g[1], b, line)
            elif cls in {"104", "1660057539"}:
                d = fields(b.split("\n", 1)[1])
                if cls == "104":
                    settings = _environment(d)
                else:
                    roots = [r.get("fileID", "") for r in d.get("m_Roots", []) if isinstance(r, dict)]
        line += b.count("\n")
    owner = {f: o if o in objects else stripped.get(o, "") for f, (_, o, _, _) in kinds.items()} | {f: f for f in objects} | stripped
    _family(objects, kinds, owner, roots)
    by_owner: dict[str, list[str]] = {}
    for fid in kinds:
        by_owner.setdefault(owner[fid], []).append(fid)
    for fid, o in objects.items():
        o["scripts"] = [s[1] for f in by_owner.get(fid, []) if kinds[f][0] == "114" and (s := re.search(r"m_Script: \{[^}]*guid: ([0-9a-f]{32})", kinds[f][2])) and not _known(kinds[f][2])]  # fmt: skip
        o["parts"] = [_kind(*kinds[f][:3]) for f in by_owner.get(fid, []) if kinds[f][0] not in {*PLACE, *HIDDEN, "1001"} and (kinds[f][0] != "114" or _known(kinds[f][2]))]  # fmt: skip
    rows = sorted(objects.items(), key=lambda kv: (not kv[1]["scripts"], not kv[1]["parts"], kv[1]["line"]))
    names = Counter(o["name"] for o in objects.values())

    def called(fid: str) -> str:
        o = objects[fid]
        return (
            f"{o['inside_of']}/{o['name']}" if names[o["name"]] > 1 and o.get("inside_of") else o["name"] or "guid:" + o.get("prefab", "")
        )

    def ref(v: dict[str, Any]) -> str:
        fid, guid = str(v.get("fileID", "0")), str(v.get("guid", ""))
        if fid == "0":
            return ""
        if guid:
            return f"{BUILTIN[fid]} de Unity" if guid.startswith("0000000000000000") and fid in BUILTIN else f"guid:{guid}:{fid}"
        return f"`{called(owner[fid])}`" if owner.get(fid) in objects else ""

    signals: list[dict[str, str]] = []
    tell = Describer(ref, layer)
    for fid, o in rows[:MAX_OBJECTS]:
        for f in by_owner.get(fid, []):
            cls, _, body, _ = kinds[f]
            data = fields(body.split("\n", 1)[1])
            if cls == "1001":
                _instance(o, data, ref)
                continue
            _component(o, cls, body, data, tell, root="inside" not in o)
            signals += _events(called(fid), data, ref)
    for o in objects.values():
        o.pop("inside_of", None)
    return {
        "name": PurePosixPath(path).stem, "path": path, "prefab": path.lower().endswith(".prefab"), "total": len(rows), "objects": [o for _, o in rows[:MAX_OBJECTS]],
        **({"signals": signals} if signals else {}), **({"settings": settings} if settings else {}),
    }  # fmt: skip


def _known(body: str) -> str:
    s = re.search(r"m_Script: \{[^}]*guid: ([0-9a-f]{32})", body)
    if s and s[1] == OLD_UI and (n := re.search(r"m_Script: \{fileID: (-?\d+)", body)):
        return KNOWN_OLD.get(n[1], "")
    named = re.search(r"m_EditorClassIdentifier: \S*::(?:\w+\.)*(\w+)", body)
    return KNOWN.get(s[1], "") if s and s[1] in KNOWN else named[1] if named and "Assembly-CSharp" not in named[0] else ""


def _kind(cls: str, _: str, body: str) -> str:
    if cls == "114":
        return _known(body)
    return CLASSES.get(cls) or (re.search(r"^(\w+):", body, re.M) or ["", f"componente {cls}"])[1]


def _family(objects: dict, kinds: dict, owner: dict, roots: list[str]) -> None:
    """Quién está dentro de quién y en qué orden: en la interfaz, el orden decide qué tapa a qué."""
    children: dict[str, list[tuple[int, int, str]]] = {}
    for f, (cls, _, body, line) in kinds.items():
        if cls not in PLACE and cls != "1001":
            continue
        me = owner[f]
        if me not in objects or (cls != "1001" and "prefab" in objects[me]):
            continue
        up = re.search(r"m_(?:Father|TransformParent): \{fileID: (-?\d+)\}", body)
        parent = owner.get(up[1], "") if up else ""
        rank = re.search(r"m_RootOrder(?:: |\n\s*value: )(-?\d+)", body)
        place = roots.index(f) if f in roots else int(rank[1]) if rank else 0
        if parent in objects:
            above = kinds.get(up[1], ("", "", "", 0))[2] if up else ""
            listed = re.search(r"m_Children:\n((?:  - .*\n)+)", above)
            siblings = re.findall(r"- \{fileID: (-?\d+)\}", listed[1]) if listed else []
            place = siblings.index(f) if f in siblings else place
            objects[me]["inside"] = objects[me]["inside_of"] = parent
        children.setdefault(parent if parent in objects else "", []).append((place, line, me))
    n = 0
    stack = [me for _, _, me in sorted(children.get("", []), reverse=True)]
    seen: set[str] = set()
    while stack:
        me = stack.pop()
        if me in seen:
            continue
        seen.add(me)
        objects[me]["order"] = n
        n += 1
        stack += [c for _, _, c in sorted(children.get(me, []), reverse=True)]
    names = Counter(o["name"] for o in objects.values())
    for o in objects.values():
        if up := o.get("inside"):
            p = objects[up]
            above = objects.get(p.get("inside_of", ""), {}) if p.get("inside_of") in objects else {}
            o["inside"] = (f"{above['name']}/" if above.get("name") and names[p["name"]] > 1 else "") + (
                p["name"] or "guid:" + p.get("prefab", "")
            )
    for o in objects.values():
        if o.get("inside_of") in objects:
            o["inside_of"] = objects[o["inside_of"]]["name"]


def _component(o: dict[str, Any], cls: str, body: str, data: dict[str, Any], tell: Describer, root: bool) -> None:
    if cls in HIDDEN:
        return
    known = _known(body) if cls == "114" else ""
    kind = known or cls
    own = cls == "114" and not known
    if cls in PLACE:
        if root and "Lienzo de interfaz" in o["parts"]:
            return  # Unity calcula el sitio del lienzo según la pantalla: lo guardado no sirve
        turn = data.get("m_LocalRotation", {})
        hint = tell.text(data.get("m_LocalEulerAnglesHint", {"x": "0", "y": "0", "z": "0"}))
        if hint == ZERO3 and isinstance(turn, dict) and any(abs(float(turn.get(k, 0))) > 1e-6 for k in "xyz"):
            data["m_LocalEulerAnglesHint"] = euler(turn)
    if cls == "212" and data.get("m_DrawMode", "0") == "0":
        data.pop("m_Size", None)  # sin efecto: la imagen mide lo que su archivo
    if known == "Text" and data.get("m_FontData", {}).get("m_BestFit") == "0":
        for k in ("m_MinSize", "m_MaxSize"):
            data["m_FontData"].pop(k, None)
    if known.startswith("TextMeshPro"):
        data = {k: v for k, v in data.items() if TMP_ONLY.match(k)}
    pairs = tell.walk(data, USUAL.get(kind, {}), own, kind=kind)
    values: dict[str, str] = {}
    for p, v in pairs[:MAX_VALUES]:
        values[p if own else shown(p)] = constraints(cls, v) if p == "m_Constraints" else f"sorting:{v}" if p == "m_SortingLayerID" else v
    if len(pairs) > MAX_VALUES:
        values["…"] = f"{len(pairs) - MAX_VALUES} valores más, mira el original"
    if own:
        s = re.search(r"m_Script: \{[^}]*guid: ([0-9a-f]{32})", body)
        name = "guid:" + s[1] if s else ""
    else:
        name = "" if cls in PLACE else known or _kind(cls, "", body)
    if values and (name or cls in PLACE):
        n, base = 2, name
        while name in o["values"]:
            name, n = f"{base} ({n})", n + 1
        o["values"][name] = values


def _instance(o: dict[str, Any], data: dict[str, Any], ref: Ref) -> None:
    """Una copia de un prefabricado: qué cambia respecto al original."""
    source = data.get("m_SourcePrefab") or data.get("m_ParentPrefab") or {}
    o["prefab"] = str(source.get("guid", ""))
    changes: dict[str, dict[str, str]] = {}
    turned = {m.get("propertyPath", "") for m in (data.get("m_Modification") or {}).get("m_Modifications", []) if isinstance(m, dict)}
    for m in (data.get("m_Modification") or {}).get("m_Modifications", []):
        if not isinstance(m, dict):
            continue
        path = str(m.get("propertyPath", ""))
        value = ref(m.get("objectReference") or {}) or str(m.get("value", ""))
        if path == "m_Name":
            o["name"] = clean(value, 120)
        elif path == "m_IsActive":
            if value == "0":
                o["hidden"] = True
        elif (
            path == "m_RootOrder"
            or (path.startswith("m_LocalRotation") and any(t.startswith("m_LocalEuler") for t in turned))
            or path.startswith("m_LocalEulerAnglesHint")
            and value == "0"
        ):
            continue
        else:
            base, _, axis = path.rpartition(".")
            if axis in {"x", "y", "z", "w", "r", "g", "b", "a"} and base:
                changes.setdefault(shown(base), {})[axis] = value
            else:
                changes[shown(path)] = {"": value}
    turn = changes.pop(shown("m_LocalRotation"), {})
    if set(turn) == set("xyzw"):
        changes["giro"] = {"": euler(turn)}
    changes = {
        k: {"": "(" + ", ".join(v.values()) + ")"} if tuple(v) in {("x", "y"), ("x", "y", "z"), ("r", "g", "b", "a")} else v
        for k, v in changes.items()
    }
    values = {k: v.get("") if "" in v else ", ".join(f"{a} = {x}" for a, x in v.items()) for k, v in changes.items()}
    values = {k: clean(str(v)) for k, v in values.items()}
    if values:
        o["values"][""] = dict(list(values.items())[:MAX_VALUES])


def _events(name: str, data: dict[str, Any], ref: Ref, prefix: str = "") -> list[dict[str, str]]:
    """Lo que se conecta en el inspector: un botón que llama a una función."""
    out = []
    for k, v in data.items():
        if not isinstance(v, dict):
            continue
        calls = v.get("m_PersistentCalls")
        if not isinstance(calls, dict):
            out += _events(name, v, ref, f"{prefix}{k}.") if "fileID" not in v else []
            continue
        for c in calls.get("m_Calls") or []:
            if isinstance(c, dict) and c.get("m_MethodName"):
                a = c.get("m_Arguments") or {}
                mode = {
                    "2": "m_ObjectArgument",
                    "3": "m_IntArgument",
                    "4": "m_FloatArgument",
                    "5": "m_StringArgument",
                    "6": "m_BoolArgument",
                }.get(str(c.get("m_Mode")), "")
                arg = a.get(mode, "")
                bind = ref(arg) if isinstance(arg, dict) else f'"{arg}"' if mode == "m_StringArgument" else str(arg)
                target = ref(c.get("m_Target") or {}).strip("`") or "sin objeto"
                out.append(
                    {
                        "from": name,
                        "signal": shown(prefix + k),
                        "to": target,
                        "method": str(c["m_MethodName"]),
                        **({"binds": bind} if mode else {}),
                    }
                )
    return out


def _environment(d: dict[str, Any]) -> list[dict[str, str]]:
    tell = Describer(lambda v: "" if v.get("fileID", "0") == "0" or "guid" not in v else f"{BUILTIN.get(str(v['fileID']), 'recurso')} de Unity" if str(v.get("guid", "")).startswith("0" * 16) else f"guid:{v.get('guid')}:{v['fileID']}")  # fmt: skip
    fog = d.get("m_Fog") == "1"
    found = {p: v for p, v in tell.walk(d, ENVIRONMENT) if p not in {"m_SpotCookie", "m_IndirectSpecularColor"} and (fog or "Fog" not in p)}
    if "m_AmbientMode" in found:
        found["m_AmbientMode"] = {"0": "0 (Skybox)", "1": "1 (Gradient)", "3": "3 (Color)"}.get(
            found["m_AmbientMode"], found["m_AmbientMode"]
        )
    return [{"name": shown(p), "value": v} for p, v in found.items()]


# --- otros recursos ---


def _refs(v: dict[str, Any]) -> str:
    fid, guid = str(v.get("fileID", "0")), str(v.get("guid", ""))
    if fid == "0" or not guid:
        return ""
    return f"{BUILTIN[fid]} de Unity" if guid.startswith("0" * 16) and fid in BUILTIN else f"guid:{guid}:{fid}"


MAT_USUAL = {
    "_BumpScale": "1", "_Cutoff": "0.5", "_DetailNormalMapScale": "1", "_DstBlend": "0", "_GlossMapScale": "1", "_Glossiness": "0.5", "_GlossyReflections": "1", "_Metallic": "0", "_Mode": "0", "_OcclusionStrength": "1",
    "_Parallax": "0.02", "_SmoothnessTextureChannel": "0", "_SpecularHighlights": "1", "_SrcBlend": "1", "_UVSec": "0", "_ZWrite": "1", "_EmissionColor": "(0, 0, 0, 1)", "_Color": WHITE,
}  # fmt: skip


def material(d: dict[str, Any]) -> dict[str, str]:
    tell = Describer(_refs)
    out = {"shader": _refs(d.get("m_Shader") or {}) or "sin localizar"}
    saved = d.get("m_SavedProperties") or {}
    for group in ("m_Colors", "m_Floats", "m_Ints", "m_TexEnvs"):
        for item in saved.get(group) or []:
            for k, v in item.items() if isinstance(item, dict) else ():
                text = _refs(v.get("m_Texture") or {}) if group == "m_TexEnvs" else tell.text(v)
                if text and MAT_USUAL.get(k) != text:
                    out[k] = text
                    scale = tell.text(v.get("m_Scale", {})) if group == "m_TexEnvs" else ""
                    if scale and scale != "(1, 1)":
                        out[f"{k} (repetición)"] = scale
    return out


def clip(d: dict[str, Any]) -> dict[str, str]:
    """Una animación: cada propiedad con sus momentos (en segundos) y valores."""
    ends = d.get("m_AnimationClipSettings") or {}
    out = {
        "fotogramas por segundo": str(d.get("m_SampleRate", "60")),
        "duración": str(ends.get("m_StopTime", "")),
        "en bucle": str(ends.get("m_LoopTime", "0")),
    }
    for group, name in (
        ("m_PositionCurves", "posición"),
        ("m_EulerCurves", "giro"),
        ("m_RotationCurves", "giro (cuaternión)"),
        ("m_ScaleCurves", "escala"),
        ("m_FloatCurves", ""),
        ("m_PPtrCurves", ""),
    ):
        for c in d.get(group) or []:
            if not isinstance(c, dict):
                continue
            who = f"{c['path']}/" if c.get("path") else ""
            curve = c.get("curve") or []
            keys = curve if isinstance(curve, list) else curve.get("m_Curve") or []
            frames = [
                f"{k.get('time')}s {_refs(k['value']) if isinstance(k.get('value'), dict) and 'fileID' in k['value'] else _plain(k.get('value', ''))}"
                for k in keys
                if isinstance(k, dict)
            ]
            out[who + (name or shown(str(c.get("attribute", "")))).replace("m_", "")] = clean(" → ".join(frames))
    for e in d.get("m_Events") or []:
        if isinstance(e, dict):
            out[f"a los {e.get('time')}s"] = f"llama a {e.get('functionName')}()"
    return {k: v for k, v in out.items() if v}


def controller(text: str) -> dict[str, str]:
    """Una máquina de animaciones: parámetros, estados y cuándo se pasa de uno a otro."""
    blocks: dict[str, tuple[str, dict[str, Any]]] = {}
    for b in re.split(r"(?m)^(?=--- !u!)", text):
        if m := HEAD.match(b):
            blocks[m[2]] = (m[1], fields(b.split("\n", 1)[1]))
    out: dict[str, str] = {}
    kinds = {"1": "Float", "3": "Int", "4": "Bool", "9": "Trigger"}
    test = {"1": "es verdadero", "2": "es falso", "3": ">", "4": "<", "6": "=", "7": "≠"}
    named = {f: str(d.get("m_Name", "")) for f, (_, d) in blocks.items()}

    def moves(origin: str, items: Any) -> None:
        for t in items or []:
            d = blocks.get(str(t.get("fileID", "")), ("", {}))[1]
            to = (
                named.get(str((d.get("m_DstState") or {}).get("fileID", "")), "")
                or named.get(str((d.get("m_DstStateMachine") or {}).get("fileID", "")), "")
                or "salida"
            )
            when = [f"{c.get('m_ConditionEvent')} {test.get(str(c.get('m_ConditionMode')), '')}" + (f" {c.get('m_EventTreshold')}" if str(c.get("m_ConditionMode")) in "3467" else "") for c in d.get("m_Conditions") or [] if isinstance(c, dict)]  # fmt: skip
            if d.get("m_HasExitTime") == "1":
                when.append(f"al {d.get('m_ExitTime')} de la animación")
            key = f"{origin} → {to}"
            n = 2
            while key in out:
                key, n = f"{origin} → {to} ({n})", n + 1
            out[key] = f"{' y '.join(when) or 'enseguida'}, transición de {d.get('m_TransitionDuration', '0')}"

    for cls, d in blocks.values():
        if cls == "91":
            for p in d.get("m_AnimatorParameters") or []:
                kind = str(p.get("m_Type"))
                start = p.get({"1": "m_DefaultFloat", "3": "m_DefaultInt"}.get(kind, "m_DefaultBool"), "0")
                out[f"parámetro {p.get('m_Name')}"] = f"{kinds.get(kind, kind)}, empieza en {start}"
    for cls, d in blocks.values():
        if cls == "1107":
            out["estado inicial"] = named.get(str((d.get("m_DefaultState") or {}).get("fileID", "")), "")
            moves("cualquier estado", d.get("m_AnyStateTransitions"))
    for cls, d in blocks.values():
        if cls == "1102":
            speed = f", velocidad {d['m_Speed']}" if d.get("m_Speed", "1") != "1" else ""
            out[f"estado {d.get('m_Name')}"] = (_refs(d.get("m_Motion") or {}) or "sin animación") + speed
            moves(str(d.get("m_Name")), d.get("m_Transitions"))
    return {k: clean(v) for k, v in out.items() if v}


def resource(path: str, text: str) -> tuple[str, dict[str, str]] | None:
    """Tipo y valores de un recurso escrito como texto, o None si no se conoce."""
    low = path.lower()
    if low.endswith((".controller", ".overridecontroller")):
        return ("Máquina de animaciones", controller(text)) if low.endswith(".controller") else None
    m = re.search(r"(?m)^--- !u!\d+ &-?\d+.*\n", text)
    data = fields(text[m.end() :].split("\n--- ")[0]) if m else {}
    if not data:
        return None
    if low.endswith(".anim"):
        return "Animación", clip(data)
    if low.endswith(".mat"):
        return "Material", material(data)
    if low.endswith((".physicsmaterial2d", ".physicmaterial")):
        return "Material físico", {shown(p): v for p, v in Describer(_refs).walk({k: v for k, v in data.items() if k != "m_Name"}, {})}
    if s := data.get("m_Script"):
        return "guid:" + str(s.get("guid", "")), dict((p, v) for p, v in Describer(_refs).walk(data, {}, own=True)[:MAX_VALUES])
    return None


def texture(text: str) -> dict[str, str]:
    """Cómo entra una imagen en el juego: su escala decide el tamaño en pantalla y sus recortes, los fotogramas."""
    if "TextureImporter:" not in text or not re.search(r"^  textureType: 8", text, re.M):
        return {}
    d = parse(text).get("TextureImporter", {})
    out = {"píxeles por unidad": str(d.get("spritePixelsToUnits", "100"))}
    look = {"0": "Point (píxeles nítidos)", "2": "Trilinear"}.get(str((d.get("textureSettings") or {}).get("filterMode", "1")))
    out |= {"filtro": look} if look else {}
    pivot = Describer(_refs).text(d.get("spritePivot", {"x": "0.5", "y": "0.5"})) or ""
    out |= {"pivote": pivot} if d.get("alignment", "0") == "9" else {}
    border = Describer(_refs).text(d.get("spriteBorder", {})) or ""
    out |= {"bordes": border} if border and border != ZERO4 else {}
    if d.get("spriteMode") == "2":
        for s in (d.get("spriteSheet") or {}).get("sprites") or []:
            if isinstance(s, dict):
                r = s.get("rect") or {}
                out[f"recorte {s.get('name')}"] = _plain({k: r.get(k, "0") for k in ("x", "y", "width", "height")})
    return out


def pieces_of(text: str) -> dict[str, str]:
    """Identificador interno → nombre de cada recorte de una imagen."""
    old = re.findall(r"^    (\d+): (.+)$", (re.search(r"^  fileIDToRecycleName:\n((?:    .*\n)+)", text, re.M) or ["", ""])[1], re.M)
    new = re.findall(r"^    - first:\s*\n\s+213: (-?\d+)\s*\n\s+second: (.+)$", text.replace("  - first", "    - first"), re.M)
    return {k: v.strip() for k, v in [*old, *new]} | _internal(text)


def _internal(text: str) -> dict[str, str]:
    out, name = {}, ""
    for m in re.finditer(r"^      name: (.+)$|^      internalID: (-?\d+)$", text, re.M):
        if m[1]:
            name = m[1].strip()
        elif name and m[2] != "0":
            out[m[2]] = name
    return out


def matrix(hexa: str, names: list[str]) -> str:
    """Parejas de capas que no chocan entre sí."""
    if len(hexa) != 256:
        return ""
    rows = [int.from_bytes(bytes.fromhex(hexa[i : i + 8]), "little") for i in range(0, 256, 8)]
    pairs = [
        f"{names[i]} y {names[j]}"
        for i in range(32)
        for j in range(i, 32)
        if i < len(names) and j < len(names) and names[i] and names[j] and not rows[i] >> j & 1
    ]
    return ", ".join(pairs)
