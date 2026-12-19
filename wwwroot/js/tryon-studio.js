// wwwroot/js/tryon-studio.js
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { FBXLoader } from 'three/addons/loaders/FBXLoader.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

export class TryOnStudio {
    constructor(containerId, options = {}) {
        this.container = document.getElementById(containerId);
        this.options = {
            phoneSlug: options.phoneSlug || '',
            phoneName: options.phoneName || '',
            initialCaseCode: options.initialCaseCode || 'OL01',
            initialCaseName: options.initialCaseName || 'Ốp Lưng MagSafe Trong Suốt',
            initialTextureUrl: options.initialTextureUrl || '',
            initialMaterialType: options.initialMaterialType || 'Silicone',
            initialCaseModelUrl: options.initialCaseModelUrl || ''
        };

        this.scene = null;
        this.camera = null;
        this.renderer = null;
        this.controls = null;

        // Group gốc chứa cả thân máy và ốp lưng
        this.phoneGroup = new THREE.Group();

        // Thân máy
        this.phoneMesh = null;
        this.phoneMeshUsesRotatedAxes = false;
        this.phoneMeshAxisOrder = null;
        this.phoneModelBaseSize = null;
        this.phoneModelBaseScale = null;
        this.phoneBodyMaterial = null;
        this.backGlassMaterial = null;
        this.frameMesh = null;

        // Ốp lưng (Shell ôm sát có khoét camera chuẩn xác)
        this.caseMesh = null;
        this.caseRimMesh = null;
        this.caseLipMesh = null;
        this.caseMaterial = null;
        this.caseEdgeMaterial = null;
        this.caseModelUrl = null;
        this.caseModelRequestUrl = null;
        this.caseModelRequestId = 0;
        this.caseModelLoadPromise = Promise.resolve();
        this.isCaseVisible = true;
        this.caseTintColor = '#e6e8ed';
        this.caseOpacity = 0.42;

        this.gltfLoader = new GLTFLoader();
        this.fbxLoader = new FBXLoader();
        this.textureLoader = new THREE.TextureLoader();

        // Canvas phục vụ vẽ hoa văn ốp (MagSafe, Da, Carbon)
        this.caseCanvas = document.createElement('canvas');
        this.caseCanvas.width = 1024;
        this.caseCanvas.height = 2048;
        this.caseCtx = this.caseCanvas.getContext('2d');
        this.caseTexture = new THREE.CanvasTexture(this.caseCanvas);
        this.caseTexture.colorSpace = THREE.SRGBColorSpace;
        this.caseTexture.flipY = true;

        this.currentCaseStyle = 'OL01'; // Preset hoặc mã sản phẩm trong database
        this.currentCaseOptions = null;
        // Trạng thái tách rời mô hình (Exploded View Animation)
        this.targetCaseX = 0.0;
        this.isExploded = false;

        this.ready = this.init();
    }

    async init() {
        // 1. Tạo Three.js Scene
        this.scene = new THREE.Scene();
        this.scene.add(this.phoneGroup);
        // Thiết lập góc nhìn 3/4 mặt lưng cho toàn bộ nhóm máy + ốp
        this.phoneGroup.rotation.set(0.04, -0.32, 0);

        // 2. Camera: lùi và hạ tâm ngắm để toàn bộ máy nằm gọn phía trên dock.
        const aspect = this.container.clientWidth / this.container.clientHeight;
        this.camera = new THREE.PerspectiveCamera(36, aspect, 0.01, 10);
        this.camera.position.set(0.057, -0.022, 0.42);

        // 3. WebGL Renderer với ACES Filmic Tone Mapping chân thực
        this.renderer = new THREE.WebGLRenderer({
            antialias: true,
            alpha: true,
            powerPreference: 'high-performance',
            preserveDrawingBuffer: true
        });
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 3));
        this.renderer.setSize(this.container.clientWidth, this.container.clientHeight);
        this.renderer.outputColorSpace = THREE.SRGBColorSpace;
        this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
        this.renderer.toneMappingExposure = 1.0;
        this.renderer.shadowMap.enabled = true;
        this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
        this.container.appendChild(this.renderer.domElement);

        this.pmremGenerator = new THREE.PMREMGenerator(this.renderer);
        const environment = new RoomEnvironment(this.renderer);
        this.scene.environment = this.pmremGenerator.fromScene(environment, 0.04).texture;
        environment.dispose();
        this.pmremGenerator.dispose();

        // 4. OrbitControls: Xoay 360 độ, zoom mượt mà
        this.controls = new OrbitControls(this.camera, this.renderer.domElement);
        this.controls.enableDamping = true;
        this.controls.dampingFactor = 0.05;
        this.controls.minDistance = 0.12;
        this.controls.maxDistance = 0.70;
        this.controls.target.set(0, -0.03, 0);

        // 5. Hệ thống ánh sáng Studio chuyên nghiệp (Key light, Rim light viền vàng, Ambient)
        this.setupLighting();

        if (this.options.phoneSlug) {
            const phoneLoaded = await this.loadPhoneModel(this.options.phoneSlug);

            if (phoneLoaded) {
                this.buildFitted3DCase();
                this.setCaseStyle(this.options.initialCaseCode || 'OL01', {
                    textureUrl: this.options.initialTextureUrl,
                    materialType: this.options.initialMaterialType,
                    modelUrl: this.options.initialCaseModelUrl
                });
                await this.caseModelLoadPromise;
            } else {
                // Khong dung model iPhone de thay the cho dien thoai chua ho tro.
                console.error(`Studio chua co mo hinh 3D cho: ${this.options.phoneSlug}`);
                this.currentCaseStyle = this.options.initialCaseCode || 'OL01';
                this.currentCaseOptions = {
                    textureUrl: this.options.initialTextureUrl,
                    materialType: this.options.initialMaterialType,
                    modelUrl: this.options.initialCaseModelUrl
                };
            }
        } else {
            this.currentCaseStyle = this.options.initialCaseCode || 'OL01';
            this.currentCaseOptions = {
                textureUrl: this.options.initialTextureUrl,
                materialType: this.options.initialMaterialType,
                modelUrl: this.options.initialCaseModelUrl
            };
        }

        window.addEventListener('resize', () => this.onResize());
        this.animate();
    }

    setupLighting() {
        // Ánh sáng môi trường Studio trung tính
        const ambient = new THREE.AmbientLight(0xffffff, 1.5);
        this.scene.add(ambient);

        // Đèn chính (Key Light) từ góc trên bên trái chiếu xuống làm nổi bật chi tiết mặt kính và camera
        const keyLight = new THREE.DirectionalLight(0xffffff, 3.2);
        keyLight.position.set(-1.8, 2.6, 3.2);
        this.scene.add(keyLight);

        // Đèn viền (Rim Light) làm nổi bật viền thép không gỉ sáng bóng như gương
        const rimLight = new THREE.DirectionalLight(0xffffff, 3.6);
        rimLight.position.set(2.4, 0.4, -1.0);
        this.scene.add(rimLight);

        // Đèn viền phụ phản chiếu sắc thái kim loại
        const rimSecondaryLight = new THREE.DirectionalLight(0xeef4ff, 1.8);
        rimSecondaryLight.position.set(-2.5, -1.5, -1.5);
        this.scene.add(rimSecondaryLight);

        // Đèn nền mềm chống góc khuất
        const fillLight = new THREE.DirectionalLight(0xffffff, 1.2);
        fillLight.position.set(0, -2.5, 2.5);
        this.scene.add(fillLight);
    }

    async loadPhoneModel(phoneSlug) {
        phoneSlug = String(phoneSlug || '').trim().toLowerCase();

        const iphoneDimensions = {
            'iphone-x': [0.0709, 0.1436, 0.0077],
            'iphone-11': [0.0757, 0.1509, 0.0083],
            'iphone-11-prm': [0.0778, 0.1580, 0.0081],
            'iphone-12': [0.0715, 0.1467, 0.0074],
            'iphone-12-prm': [0.0781, 0.1608, 0.0074],
            'iphone-13': [0.0715, 0.1467, 0.00765],
            'iphone-13-prm': [0.0781, 0.1608, 0.00765],
            'iphone-14-prm': [0.0776, 0.1607, 0.00785],
            'iphone-15-pro-max': [0.0767, 0.1599, 0.00825],
            'iphone-15-pro': [0.0706, 0.1466, 0.00825],
            'iphone-16-pro-max': [0.0776, 0.1630, 0.00825],
            'iphone-17-prm': [0.0780, 0.1634, 0.00875],
            'iphone-18-prm': [0.0776, 0.1630, 0.00825],
            'redmi-note-10-pro': [0.0765, 0.1640, 0.0081]
        };

        const modelPaths = {
            'iphone-x': '/models/phones/iphone-x/iphone_x.glb',
            'iphone-11': '/models/phones/iphone-11.glb',
            'iphone-11-prm': '/models/phones/iphone-11-prm.glb',
            'iphone-12': '/models/phones/iphone-12.glb',
            'iphone-12-prm': '/models/phones/iphone-12-prm.glb',
            'iphone-13': '/models/phones/iphone-13.glb',
            'iphone-13-prm': '/models/phones/iphone-13-prm.glb',
            'iphone-14-prm': '/models/phones/iphone-14-prm.glb',
            'iphone-15-pro': '/models/phones/iphone-15-pro.glb',
            'iphone-16-pro-max': '/models/phones/iphone-16-pro-max-no-sim-desert-titanium.glb',
            'iphone-17-prm': '/models/phones/iphone-17-prm.glb',
            'iphone-18-prm': '/models/phones/iphone-18-prm.glb'
        };

        const isIPhone = Object.hasOwn(iphoneDimensions, phoneSlug);
        const isIPhoneXModel = phoneSlug === 'iphone-x';
        const glbPath = modelPaths[phoneSlug];

        this.clearPhoneModel();
        this.phoneModelBaseSize = null;
        this.phoneModelBaseScale = null;
        this.phoneMeshAxisOrder = null;
        this.phoneMeshUsesRotatedAxes = false;

        try {
            if (!glbPath) {
                throw new Error(`Chua co file GLB cho dong may: ${phoneSlug}`);
            }

            const gltf = await this.gltfLoader.loadAsync(glbPath);

            this.phoneMesh = new THREE.Group();
            this.phoneMesh.add(gltf.scene);
            this.options.phoneSlug = phoneSlug;

            const modelRotations = {
                'iphone-x': [0, Math.PI, 0],
                'iphone-11': [0, 0, 0],
                'iphone-11-prm': [0, 0, 0],
                'iphone-12': [0, Math.PI, 0],
                'iphone-12-prm': [0, Math.PI, 0],
                'iphone-13': [0, 0, 0],
                'iphone-13-prm': [0, 0, 0],
                'iphone-14-prm': [0, 0, 0],
                'iphone-15-pro': [0, 0, 0],
                'iphone-16-pro-max': [0, -Math.PI / 2, 0],
                'iphone-17-prm': [0, -Math.PI / 2, 0],
                'iphone-18-prm': [0, Math.PI, 0]
            };

            const rot = modelRotations[phoneSlug] || [0, 0, 0];
            gltf.scene.rotation.set(...rot);
            gltf.scene.updateMatrixWorld(true);

            let innerBounds = new THREE.Box3().setFromObject(gltf.scene);
            let innerSize = innerBounds.getSize(new THREE.Vector3());

            if (innerSize.x > innerSize.y) {
                gltf.scene.rotation.z -= Math.PI / 2;
                gltf.scene.updateMatrixWorld(true);
                innerBounds = new THREE.Box3().setFromObject(gltf.scene);
                innerSize = innerBounds.getSize(new THREE.Vector3());
            }

            // Nếu mô hình GLB bị lỗi kích thước khối lập phương (như một số file Sketchfab nén dummy)
            const isCube = (Math.abs(innerSize.x - innerSize.y) < 0.005 && Math.abs(innerSize.y - innerSize.z) < 0.005);
            if (isCube) {
                throw new Error(`File GLB ${phoneSlug} bị lỗi hình học khối, chuyển sang mô hình dựng chuẩn xác.`);
            }

            if (innerSize.x <= 0 || innerSize.y <= 0 || innerSize.z <= 0) {
                throw new Error(`Kich thuoc GLB khong hop le: ${glbPath}`);
            }

            const dimensions = iphoneDimensions[phoneSlug] || [
                innerSize.x,
                innerSize.y,
                innerSize.z
            ];

            const scaleX = dimensions[0] / innerSize.x;
            const scaleY = dimensions[1] / innerSize.y;
            // Tỷ lệ trục Z theo tỷ lệ tự nhiên của mô hình để không làm bẹp dí thân máy (camera lồi về phía lưng)
            const scaleZ = (scaleX + scaleY) / 2;

            // Căn giữa mô hình:
            // Trục X và Y căn theo tâm hình học của máy
            // Trục Z: Thân máy mọi dòng iPhone chuẩn CAD luôn được dựng đối xứng quanh Z = 0
            // (mặt kính trước nằm tại [-depth/2], mặt lưng tại [+depth/2], cụm camera lồi về +Z).
            const bodyCenterX = (innerBounds.min.x + innerBounds.max.x) / 2;
            const bodyCenterY = (innerBounds.min.y + innerBounds.max.y) / 2;

            gltf.scene.position.set(-bodyCenterX, -bodyCenterY, 0);

            const structSpec = this.getPhoneStructuralSpec(phoneSlug);
            this.phoneDimensions = {
                width: dimensions[0],
                height: dimensions[1],
                depth: dimensions[2],
                radius: structSpec.cornerRadius
            };

            // Tọa độ đo đạc chuẩn xác 100% từ mô hình CAD và GLB thực tế của từng dòng máy
            const cameraSpecs = {
                'iphone-x': { x: -0.02406, y: 0.05391, width: 0.01062, height: 0.02444, radius: 0.0056 },
                'iphone-11': { x: -0.01964, y: 0.05583, width: 0.02478, height: 0.02824, radius: 0.0075 },
                'iphone-11-prm': { x: -0.0189, y: 0.0587, width: 0.0285, height: 0.0285, radius: 0.0075 },
                'iphone-12': { x: -0.0167, y: 0.0530, width: 0.0292, height: 0.0322, radius: 0.0075 },
                'iphone-12-prm': { x: -0.0201, y: 0.0614, width: 0.0285, height: 0.0290, radius: 0.0075 },
                'iphone-13': { x: -0.0176, y: 0.0553, width: 0.0305, height: 0.0315, radius: 0.0080 },
                'iphone-13-prm': { x: -0.0168, y: 0.0572, width: 0.0378, height: 0.0398, radius: 0.0080 },
                'iphone-14-prm': { x: -0.01550, y: 0.05645, width: 0.0370, height: 0.0390, radius: 0.0080 },
                'iphone-15-pro-max': { x: -0.0157, y: 0.0565, width: 0.0380, height: 0.0400, radius: 0.0080 },
                'iphone-15-pro': { x: -0.0140, y: 0.0515, width: 0.0351, height: 0.0366, radius: 0.0075 },
                'iphone-16-pro-max': { x: -0.0154, y: 0.0577, width: 0.0376, height: 0.0392, radius: 0.0085 },
                'iphone-17-prm': { x: 0.0, y: 0.0579, width: 0.0688, height: 0.0392, radius: 0.0090 },
                'iphone-18-prm': { x: 0.0, y: 0.0575, width: 0.0698, height: 0.0410, radius: 0.0090 },
                'redmi-note-10-pro': { x: -0.0210, y: 0.0520, width: 0.0280, height: 0.0460, radius: 0.0080 }
            };

            this.cameraPlateauInfo = cameraSpecs[phoneSlug] || cameraSpecs['iphone-16-pro-max'];

            this.phoneMesh.scale.set(scaleX, scaleY, scaleZ);

            this.phoneMesh.rotation.set(0, 0, 0);
            this.phoneMesh.position.set(0, 0, 0);
            this.phoneMeshUsesRotatedAxes = false;
            this.isIPhoneX = isIPhoneXModel;
            this.phoneMesh.updateMatrixWorld(true);

            this.phoneModelBaseSize = new THREE.Vector3(...dimensions);
            this.phoneModelBaseScale = this.phoneMesh.scale.clone();

            const maxAnisotropy = Math.min(
                this.renderer.capabilities.getMaxAnisotropy(),
                8
            );

            this.phoneMesh.traverse(object => {
                if (!object.isMesh) return;

                object.castShadow = true;
                object.receiveShadow = true;

                const materials = Array.isArray(object.material)
                    ? object.material
                    : [object.material];

                materials.forEach(material => {
                    if (!material) return;

                    [
                        'map',
                        'emissiveMap',
                        'normalMap',
                        'roughnessMap',
                        'metalnessMap'
                    ].forEach(key => {
                        if (material[key]) {
                            material[key].anisotropy = maxAnisotropy;
                        }
                    });

                    if (isIPhoneXModel) {
                        const materialName = (material.name || '').toLowerCase();

                        if (materialName.includes('metal.frame')) {
                            this.phoneBodyMaterial = material;
                        }

                        if (materialName.includes('white_plastic')) {
                            this.backGlassMaterial = material;
                        }
                    }

                    if ('envMapIntensity' in material) {
                        material.envMapIntensity = 1.2;
                    }
                });
            });

            this.phoneGroup.add(this.phoneMesh);
            console.log(`Da tai mo hinh dien thoai: ${phoneSlug}`);
            return true;
        } catch (error) {
            console.warn(`Đang dùng mô hình 3D chuẩn xác cho "${phoneSlug}".`, error);

            if (phoneSlug === 'redmi-note-10-pro') {
                this.createPhotorealisticRedmiNote10Pro('#83a4d4');
                return true;
            }

            if (phoneSlug === 'iphone-x') {
                this.createPhotorealisticIPhoneX();
                return true;
            }

            if (phoneSlug === 'iphone-11' || phoneSlug === 'iphone-12' || phoneSlug === 'iphone-13') {
                this.createPhotorealisticIPhone11('#c7d8ca', phoneSlug);
                return true;
            }

            // Mọi dòng Pro, Pro Max, PRM và các thế hệ mới
            this.createPhotorealisticIPhone15Pro(phoneSlug);
            return true;
        }
    }

    clearPhoneModel() {
        if (this.phoneMesh) {
            this.phoneGroup.remove(this.phoneMesh);
            this.phoneMesh = null;
        }
        if (this.caseMesh) {
            this.phoneGroup.remove(this.caseMesh);
            this.caseMesh = null;
        }
        this.caseRimMesh = null;
        this.caseLipMesh = null;
        this.caseModelRequestId++;
        this.caseModelRequestUrl = null;
        this.caseModelUrl = null;
        this.options.phoneSlug = '';
        this.phoneDimensions = null;
        this.cameraPlateauInfo = null;
        this.phoneModelBaseSize = null;
        this.phoneModelBaseScale = null;
    }

    applyDetectionPose(pose) {
        if (!pose || !this.phoneMesh) return;

        const baseSize = this.phoneModelBaseSize || new THREE.Vector3(
            this.phoneDimensions.width,
            this.phoneDimensions.height,
            this.phoneDimensions.depth
        );
        const baseScale = this.phoneModelBaseScale || this.phoneMesh.scale.clone();
        const targetScale = pose.scale;

        if (
            Array.isArray(targetScale) &&
            targetScale.length >= 3 &&
            targetScale.slice(0, 3).every(value => Number.isFinite(value) && value > 0) &&
            baseSize.x > 0 && baseSize.y > 0 && baseSize.z > 0
        ) {
            if (this.phoneMeshAxisOrder) {
                const nextScale = baseScale.toArray();
                this.phoneMeshAxisOrder.forEach((sourceAxis, outputAxis) => {
                    nextScale[sourceAxis] *= targetScale[outputAxis] / baseSize.getComponent(outputAxis);
                });
                this.phoneMesh.scale.set(...nextScale);
            } else if (this.phoneMeshUsesRotatedAxes) {
                this.phoneMesh.scale.set(
                    baseScale.x * targetScale[2] / baseSize.z,
                    baseScale.y * targetScale[1] / baseSize.y,
                    baseScale.z * targetScale[0] / baseSize.x
                );
            } else {
                this.phoneMesh.scale.set(
                    baseScale.x * targetScale[0] / baseSize.x,
                    baseScale.y * targetScale[1] / baseSize.y,
                    baseScale.z * targetScale[2] / baseSize.z
                );
            }
            this.phoneDimensions = {
                width: targetScale[0],
                height: targetScale[1],
                depth: targetScale[2],
                radius: Math.min(targetScale[0], targetScale[1]) * 0.12
            };
            const slug = this.options.phoneSlug;
            const specs = {
                'iphone-x': { x: -0.02406, y: 0.05391, width: 0.01062, height: 0.02444, radius: 0.0056 },
                'iphone-11': { x: -0.01964, y: 0.05583, width: 0.02478, height: 0.02824, radius: 0.0075 },
                'iphone-11-prm': { x: -0.0189, y: 0.0587, width: 0.0285, height: 0.0285, radius: 0.0075 },
                'iphone-12': { x: -0.0167, y: 0.0530, width: 0.0270, height: 0.0305, radius: 0.0075 },
                'iphone-12-prm': { x: -0.0195, y: 0.0609, width: 0.0285, height: 0.0290, radius: 0.0075 },
                'iphone-13': { x: -0.0176, y: 0.0553, width: 0.0305, height: 0.0315, radius: 0.0080 },
                'iphone-13-prm': { x: -0.0160, y: 0.0560, width: 0.0370, height: 0.0390, radius: 0.0080 },
                'iphone-14-prm': { x: -0.0158, y: 0.0563, width: 0.0380, height: 0.0400, radius: 0.0080 },
                'iphone-15-pro-max': { x: -0.0157, y: 0.0565, width: 0.0380, height: 0.0400, radius: 0.0080 },
                'iphone-15-pro': { x: -0.0140, y: 0.0515, width: 0.0340, height: 0.0350, radius: 0.0075 },
                'iphone-16-pro-max': { x: -0.0180, y: 0.0577, width: 0.0320, height: 0.0365, radius: 0.0085 },
                'iphone-17-prm': { x: -0.0150, y: 0.0573, width: 0.0320, height: 0.0365, radius: 0.0085 },
                'iphone-18-prm': { x: -0.0156, y: 0.0576, width: 0.0320, height: 0.0365, radius: 0.0085 }
            }[slug] || { x: -0.0180, y: 0.0577, width: 0.0320, height: 0.0365, radius: 0.0085 };
            const scaleRatioX = baseSize.x > 0 ? targetScale[0] / baseSize.x : 1;
            const scaleRatioY = baseSize.y > 0 ? targetScale[1] / baseSize.y : 1;
            this.cameraPlateauInfo = {
                x: specs.x * scaleRatioX,
                y: specs.y * scaleRatioY,
                width: specs.width * scaleRatioX,
                height: specs.height * scaleRatioY,
                radius: specs.radius * scaleRatioX
            };
            this.phoneModelBaseSize = baseSize.clone();
            this.phoneModelBaseScale = baseScale.clone();
        }

        const rotation = pose.rotation;
        if (Array.isArray(rotation)) {
            const values = Array.isArray(rotation[0]) ? rotation.flat() : rotation;
            if (values.length === 9 && values.every(Number.isFinite)) {
                const matrix = new THREE.Matrix4().set(
                    values[0], values[1], values[2], 0,
                    values[3], values[4], values[5], 0,
                    values[6], values[7], values[8], 0,
                    0, 0, 0, 1
                );
                this.phoneGroup.rotation.setFromRotationMatrix(matrix);
            }
        }

        const translation = pose.translation;
        if (Array.isArray(translation) && translation.length >= 3 && translation.slice(0, 3).every(Number.isFinite)) {
            const nextPosition = new THREE.Vector3(...translation.slice(0, 3));
            const offset = nextPosition.sub(this.phoneGroup.position);
            this.phoneGroup.position.add(offset);
            this.camera.position.add(offset);
            this.controls.target.add(offset);
            this.controls.update();
        }
    }

    // ==================================================================================
    // NÂNG CẤP VẬT LIỆU PBR PHOTOREALISTIC CHO IPHONE X (GIỐNG 100% ẢNH THẬT NGOÀI ĐỜI)
    // ==================================================================================
    enhanceIPhoneXMaterials(phoneGroup, colorHex = '#f4f5f7') {
        const isSpaceGray = (colorHex.toLowerCase().includes('414247') || 
                             colorHex.toLowerCase().includes('26') || 
                             colorHex.toLowerCase().includes('black') || 
                             colorHex.toLowerCase().includes('3c'));

        const frameColor = isSpaceGray ? 0x36383e : 0xf0f2f5;
        const backGlassColor = isSpaceGray ? 0x24252a : 0xf8f9fa;
        const logoColor = isSpaceGray ? 0x1d1e22 : 0xd8dae0;
        const textColor = isSpaceGray ? 0x585a62 : 0x626570;

        // 1. Khung thép không gỉ bóng loáng như gương (Surgical-grade Stainless Steel Mirror Finish)
        const frameMat = new THREE.MeshPhysicalMaterial({
            color: frameColor,
            metalness: 0.98,
            roughness: isSpaceGray ? 0.12 : 0.05,
            clearcoat: 1.0,
            clearcoatRoughness: 0.03,
            reflectivity: 0.98,
            envMapIntensity: 2.4,
            name: "IPhoneX_Stainless_Steel"
        });

        // 2. Mặt lưng kính trắng bóng loáng (Porcelain Glossy Glass) giống hệt ảnh thật ngoài đời
        const backGlassMat = new THREE.MeshPhysicalMaterial({
            color: backGlassColor,
            roughness: 0.04,
            metalness: 0.02,
            clearcoat: 1.0,
            clearcoatRoughness: 0.02,
            reflectivity: 0.95,
            transmission: 0.06,
            ior: 1.52,
            envMapIntensity: 1.8,
            name: "IPhoneX_Back_Glass"
        });

        // 3. Logo Apple gương phản chiếu (Mirror-polished Chrome Apple Logo)
        const appleLogoMat = new THREE.MeshPhysicalMaterial({
            color: logoColor,
            metalness: 0.98,
            roughness: 0.03,
            clearcoat: 1.0,
            clearcoatRoughness: 0.02,
            envMapIntensity: 2.6,
            name: "IPhoneX_Apple_Logo"
        });

        // 4. Chữ "iPhone" kim loại khắc chìm thanh lịch
        const textMat = new THREE.MeshPhysicalMaterial({
            color: textColor,
            metalness: 0.70,
            roughness: 0.15,
            clearcoat: 0.85,
            name: "IPhoneX_Text"
        });

        // 5. Cụm camera kép hình viên thuốc dọc: Viền thép chrome + nền kính đen obsidian + thấu kính sapphire
        const camBumpHousingMat = new THREE.MeshPhysicalMaterial({
            color: 0x08090b,
            metalness: 0.40,
            roughness: 0.06,
            clearcoat: 1.0,
            clearcoatRoughness: 0.04,
            envMapIntensity: 1.6
        });

        const camBezelRingMat = new THREE.MeshPhysicalMaterial({
            color: frameColor,
            metalness: 0.98,
            roughness: 0.06,
            clearcoat: 1.0,
            envMapIntensity: 2.2
        });

        const camLensGlassMat = new THREE.MeshPhysicalMaterial({
            color: 0x070815,
            roughness: 0.02,
            metalness: 0.45,
            transmission: 0.40,
            ior: 1.77,
            clearcoat: 1.0,
            clearcoatRoughness: 0.02,
            envMapIntensity: 2.2
        });

        const flashMat = new THREE.MeshStandardMaterial({
            color: 0xfffbe8,
            roughness: 0.25,
            metalness: 0.20
        });

        // 6. Màn hình Super Retina OLED đen sâu bóng
        const screenMat = new THREE.MeshPhysicalMaterial({
            color: 0x020204,
            roughness: 0.03,
            metalness: 0.92,
            clearcoat: 1.0,
            clearcoatRoughness: 0.02,
            envMapIntensity: 1.5
        });

        // 7. Vạch ăng ten trên khung thép
        const antennaMat = new THREE.MeshStandardMaterial({
            color: isSpaceGray ? 0x202124 : 0xd2d4d8,
            roughness: 0.50,
            metalness: 0.10
        });

        this.phoneBodyMaterial = frameMat;
        this.backGlassMaterial = backGlassMat;

        phoneGroup.traverse(object => {
            if (!object.isMesh) return;
            object.castShadow = true;
            object.receiveShadow = true;

            const name = object.name;
            if (name === 'Object_5') {
                object.material = appleLogoMat;
            } else if (name === 'Object_7') {
                object.material = backGlassMat;
            } else if (name === 'Object_12') {
                object.material = frameMat;
            } else if (name === 'Object_26') {
                object.material = textMat;
            } else if (name === 'Object_11' || name === 'Object_8') {
                object.material = screenMat;
            } else if (name === 'Object_14') {
                object.material = camBezelRingMat;
            } else if (name === 'Object_19' || name === 'Object_20') {
                object.material = camBumpHousingMat;
            } else if (name === 'Object_15' || name === 'Object_16' || name === 'Object_17') {
                object.material = camLensGlassMat;
            } else if (name === 'Object_10') {
                object.material = flashMat;
            } else if (name >= 'Object_28' && name <= 'Object_31') {
                object.material = antennaMat;
            } else if (name >= 'Object_33' && name <= 'Object_51') {
                object.material = frameMat;
            }
        });
    }

    // ==================================================================================
    // TẠO MÔ HÌNH IPHONE X PHOTOREALISTIC 100% CHUẨN XÁC NGOÀI ĐỜI (GIỐNG HỆT ẢNH 3)
    // ==================================================================================
    createPhotorealisticIPhoneX(colorHex = '#f4f5f7') {
        if (this.phoneMesh) {
            this.phoneGroup.remove(this.phoneMesh);
        }

        this.phoneMeshUsesRotatedAxes = false;
        this.isIPhoneX = true;
        this.options.phoneSlug = 'iphone-x';

        const group = new THREE.Group();
        group.name = "Phone_Model_Group_IPhoneX";

        // Kích thước thật CAD iPhone X (70.9mm x 143.6mm x 7.7mm)
        const width = 0.0709;
        const height = 0.1436;
        const depth = 0.0077;
        const radius = 0.0088;

        this.phoneDimensions = { width, height, depth, radius };

        const isSpaceGray = (colorHex.toLowerCase().includes('414247') || 
                             colorHex.toLowerCase().includes('26') || 
                             colorHex.toLowerCase().includes('black') || 
                             colorHex.toLowerCase().includes('2c') ||
                             colorHex.toLowerCase().includes('3c'));

        const frameColor = isSpaceGray ? 0x2e3036 : 0xf2f4f7;
        const backGlassColor = isSpaceGray ? 0x222428 : 0xf9fafc;

        // 1. Khung thép y tế không gỉ bo cong đánh bóng như gương (Surgical-Grade Stainless Steel Mirror Frame)
        const frameShape = this.createRoundedRectShape(width, height, radius);
        const extrudeSettings = {
            depth: depth,
            bevelEnabled: true,
            bevelSegments: 10,
            steps: 1,
            bevelSize: 0.0022,
            bevelThickness: 0.0022
        };
        const frameGeo = new THREE.ExtrudeGeometry(frameShape, extrudeSettings);
        frameGeo.center();

        this.phoneBodyMaterial = new THREE.MeshPhysicalMaterial({
            color: frameColor,
            metalness: 0.99,
            roughness: isSpaceGray ? 0.08 : 0.03,
            clearcoat: 1.0,
            clearcoatRoughness: 0.02,
            reflectivity: 0.99,
            envMapIntensity: 2.6,
            name: "IPhoneX_Stainless_Steel"
        });
        this.frameMesh = new THREE.Mesh(frameGeo, this.phoneBodyMaterial);
        group.add(this.frameMesh);

        // 2. Nút bấm vật lý khung thép (Power bên phải, Volume & Mute bên trái)
        this.addIPhoneXButtons(group, width, height, depth, isSpaceGray);

        // 3. Mặt lưng kính chuẩn 100% tài nguyên người dùng cung cấp
        const backTextureUrl = isSpaceGray 
            ? '/images/iphone-x/back-spacegray.png?v=2'
            : '/images/iphone-x/back-silver.png?v=2';

        const backTex = this.textureLoader.load(backTextureUrl);
        backTex.colorSpace = THREE.SRGBColorSpace;
        backTex.anisotropy = Math.min(this.renderer.capabilities.getMaxAnisotropy(), 8);

        const backGlassGeo = new THREE.PlaneGeometry(width * 0.968, height * 0.968);
        this.backGlassMaterial = new THREE.MeshPhysicalMaterial({
            color: isSpaceGray ? 0x24262b : 0xf8fafc,
            map: backTex,
            roughness: 0.02,
            metalness: 0.04,
            clearcoat: 1.0,
            clearcoatRoughness: 0.01,
            reflectivity: 0.98,
            transmission: 0.02,
            ior: 1.52,
            envMapIntensity: 2.2,
            name: "IPhoneX_Back_Glass"
        });
        const backGlassMesh = new THREE.Mesh(backGlassGeo, this.backGlassMaterial);
        backGlassMesh.position.z = depth / 2 + 0.0020;
        group.add(backGlassMesh);

        // 4. Màn hình phía trước Super Retina HD OLED có Tai thỏ (The Notch) và hình nền chính thức iPhone X
        this.addIPhoneXFrontScreen(group, width, height, depth);

        // 5. Cụm camera kép dạng viên thuốc dọc chuẩn 100% CAD Apple (Vertical Dual Pill Camera)
        const bumpW = 0.01062;
        const bumpH = 0.02444;
        const bumpR = 0.0056; // 5.6 mm
        const bumpX = -0.02406;
        const bumpY = 0.05391;

        this.cameraPlateauInfo = {
            x: bumpX,
            y: bumpY,
            width: bumpW,
            height: bumpH,
            radius: bumpR
        };

        // Gờ nền đen obsidian trong viên thuốc
        const camPillShape = this.createRoundedRectShape(bumpW, bumpH, bumpR);
        const camBumpGeo = new THREE.ExtrudeGeometry(camPillShape, {
            depth: 0.0016,
            bevelEnabled: true,
            bevelSegments: 5,
            bevelSize: 0.0006,
            bevelThickness: 0.0006
        });
        camBumpGeo.center();

        const camBumpMat = new THREE.MeshPhysicalMaterial({
            color: 0x07080a,
            roughness: 0.04,
            metalness: 0.35,
            clearcoat: 1.0,
            clearcoatRoughness: 0.02,
            envMapIntensity: 2.0
        });
        const camBump = new THREE.Mesh(camBumpGeo, camBumpMat);
        camBump.position.set(bumpX, bumpY, depth / 2 + 0.0028);
        group.add(camBump);

        // Viền thép bóng loáng bao quanh viên thuốc (Chrome Pill Bezel)
        const bezelShape = this.createRoundedRectShape(bumpW + 0.0008, bumpH + 0.0008, bumpR + 0.0004);
        const bezelHole = this.createRoundedRectPath(-bumpW/2, -bumpH/2, bumpW, bumpH, bumpR);
        bezelShape.holes.push(bezelHole);
        const bezelGeo = new THREE.ExtrudeGeometry(bezelShape, {
            depth: 0.0018,
            bevelEnabled: true,
            bevelSegments: 3,
            bevelSize: 0.0002,
            bevelThickness: 0.0002
        });
        bezelGeo.center();
        const bezelMesh = new THREE.Mesh(bezelGeo, this.phoneBodyMaterial);
        bezelMesh.position.set(bumpX, bumpY, depth / 2 + 0.0029);
        group.add(bezelMesh);

        // Hai ống kính camera sapphire (Top Wide Lens & Bottom Telephoto Lens)
        const lensCenters = [
            { y: bumpY + bumpH * 0.25 }, // Top 12MP Wide
            { y: bumpY - bumpH * 0.25 }  // Bottom 12MP Telephoto
        ];

        lensCenters.forEach(pos => {
            // Vành chrome bảo vệ ống kính
            const ringGeo = new THREE.CylinderGeometry(0.0040, 0.0040, 0.0008, 32);
            const ringMat = new THREE.MeshStandardMaterial({
                color: isSpaceGray ? 0x484b54 : 0xe2e5ec,
                roughness: 0.06,
                metalness: 0.98
            });
            const ringMesh = new THREE.Mesh(ringGeo, ringMat);
            ringMesh.rotation.x = Math.PI / 2;
            ringMesh.position.set(bumpX, pos.y, depth / 2 + 0.0038);
            group.add(ringMesh);

            // Vòng đen quang học
            const innerRingGeo = new THREE.CylinderGeometry(0.0033, 0.0033, 0.0009, 28);
            const innerRingMat = new THREE.MeshBasicMaterial({ color: 0x050608 });
            const innerMesh = new THREE.Mesh(innerRingGeo, innerRingMat);
            innerMesh.rotation.x = Math.PI / 2;
            innerMesh.position.set(bumpX, pos.y, depth / 2 + 0.0039);
            group.add(innerMesh);

            // Thấu kính sapphire lồi phản chiếu ánh xanh tím
            const lensGeo = new THREE.SphereGeometry(0.0028, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2);
            const lensMat = new THREE.MeshPhysicalMaterial({
                color: 0x0e1022,
                roughness: 0.02,
                metalness: 0.30,
                transmission: 0.35,
                ior: 1.77,
                clearcoat: 1.0,
                clearcoatRoughness: 0.02,
                envMapIntensity: 2.4
            });
            const lensMesh = new THREE.Mesh(lensGeo, lensMat);
            lensMesh.position.set(bumpX, pos.y, depth / 2 + 0.0041);
            group.add(lensMesh);
        });

        // Đèn Quad-LED True Tone Flash ở giữa hai camera
        const flashGeo = new THREE.CylinderGeometry(0.0019, 0.0019, 0.0005, 24);
        const flashMat = new THREE.MeshStandardMaterial({
            color: 0xfff6dc,
            roughness: 0.25,
            metalness: 0.20
        });
        const flashMesh = new THREE.Mesh(flashGeo, flashMat);
        flashMesh.rotation.x = Math.PI / 2;
        flashMesh.position.set(bumpX, bumpY, depth / 2 + 0.0037);
        group.add(flashMesh);

        // Lỗ mic thu âm nhỏ cạnh flash
        const micGeo = new THREE.CylinderGeometry(0.0005, 0.0005, 0.0006, 16);
        const micMat = new THREE.MeshBasicMaterial({ color: 0x020202 });
        const micMesh = new THREE.Mesh(micGeo, micMat);
        micMesh.rotation.x = Math.PI / 2;
        micMesh.position.set(bumpX + 0.0022, bumpY - 0.0038, depth / 2 + 0.0037);
        group.add(micMesh);

        // Giữ vị trí (0, 0, 0) để đồng bộ 100% với ốp lưng và camera
        group.rotation.set(0, 0, 0);
        group.position.set(0, 0, 0);

        this.phoneMesh = group;
        this.phoneGroup.add(this.phoneMesh);
    }

    // Vẽ mặt lưng kính chuẩn xác: Logo Apple chrome phản chiếu + chữ "iPhone" thanh mảnh
    generateIPhoneXBackTexture(baseColorHex, isSpaceGray = false) {
        const canvas = document.createElement('canvas');
        canvas.width = 1024;
        canvas.height = 2048;
        const ctx = canvas.getContext('2d');

        // 1. Nền kính trắng sứ bóng loáng hoặc xám không gian
        const bgHex = typeof baseColorHex === 'number' 
            ? `#${baseColorHex.toString(16).padStart(6, '0')}` 
            : baseColorHex;
        ctx.fillStyle = bgHex;
        ctx.fillRect(0, 0, canvas.width, canvas.height);

        // 2. Vẽ Logo Apple phản chiếu ánh kim sáng bóng như gương (chuẩn tỉ lệ Ảnh 3)
        ctx.save();
        ctx.translate(512, 720); // Vị trí 1/3 phía trên chuẩn ảnh mẫu
        ctx.scale(1.08, 1.08);

        // Màu gradient ánh kim chrome cho logo Apple
        const appleGrad = ctx.createLinearGradient(-40, -100, 40, 100);
        if (isSpaceGray) {
            appleGrad.addColorStop(0, '#2a2c32');
            appleGrad.addColorStop(0.5, '#444750');
            appleGrad.addColorStop(1, '#1e2025');
        } else {
            appleGrad.addColorStop(0, '#e8ebf0');
            appleGrad.addColorStop(0.3, '#ffffff');
            appleGrad.addColorStop(0.7, '#c6cbd4');
            appleGrad.addColorStop(1, '#b0b6c2');
        }
        ctx.fillStyle = appleGrad;

        // Lá quả táo
        ctx.beginPath();
        ctx.ellipse(8, -130, 22, 38, Math.PI / 4, 0, Math.PI * 2);
        ctx.fill();

        // Thân quả táo
        ctx.beginPath();
        ctx.arc(-42, -20, 68, 0, Math.PI * 2);
        ctx.arc(42, -20, 68, 0, Math.PI * 2);
        ctx.arc(-34, 42, 75, 0, Math.PI * 2);
        ctx.arc(34, 42, 75, 0, Math.PI * 2);
        ctx.fill();

        // Vết cắn khuyết đặc trưng
        ctx.globalCompositeOperation = 'destination-out';
        ctx.beginPath();
        ctx.arc(88, -10, 48, 0, Math.PI * 2);
        ctx.fill();

        // Khuyết trên cuống
        ctx.beginPath();
        ctx.arc(0, -90, 22, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        // 3. Chữ "iPhone" thanh lịch in chìm ở phần đáy lưng chuẩn Ảnh 3
        ctx.save();
        ctx.font = '500 46px -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillStyle = isSpaceGray ? 'rgba(120, 125, 138, 0.75)' : 'rgba(92, 98, 110, 0.82)';
        ctx.letterSpacing = '2px';
        ctx.fillText('iPhone', 512, 1620);
        ctx.restore();

        const tex = new THREE.CanvasTexture(canvas);
        tex.colorSpace = THREE.SRGBColorSpace;
        tex.flipY = false;
        return tex;
    }

    addIPhoneXButtons(group, w, h, d, isSpaceGray) {
        const btnMat = this.phoneBodyMaterial;

        // Nút Nguồn / Siri (Cạnh trái -X khi nhìn mặt lưng, đồng nhất 100% với file GLB)
        const powerGeo = new THREE.BoxGeometry(0.0012, 0.0165, 0.0022);
        const powerBtn = new THREE.Mesh(powerGeo, btnMat);
        powerBtn.position.set(-w / 2 - 0.0006, 0.0240, 0);
        group.add(powerBtn);

        // Cần gạt Rung / Chuông Mute switch (Cạnh phải +X khi nhìn mặt lưng)
        const muteGeo = new THREE.BoxGeometry(0.0012, 0.0058, 0.0018);
        const muteBtn = new THREE.Mesh(muteGeo, btnMat);
        muteBtn.position.set(w / 2 + 0.0006, 0.0495, 0);
        group.add(muteBtn);

        // Nút Tăng âm lượng (+X)
        const volUpGeo = new THREE.BoxGeometry(0.0012, 0.0106, 0.0022);
        const volUpBtn = new THREE.Mesh(volUpGeo, btnMat);
        volUpBtn.position.set(w / 2 + 0.0006, 0.0365, 0);
        group.add(volUpBtn);

        // Nút Giảm âm lượng (+X)
        const volDownGeo = new THREE.BoxGeometry(0.0012, 0.0106, 0.0022);
        const volDownBtn = new THREE.Mesh(volDownGeo, btnMat);
        volDownBtn.position.set(w / 2 + 0.0006, 0.0233, 0);
        group.add(volDownBtn);

        // Cổng Lightning dưới đáy
        const portGeo = new THREE.BoxGeometry(0.0085, 0.0020, 0.0014);
        const portMat = new THREE.MeshBasicMaterial({ color: 0x050608 });
        const port = new THREE.Mesh(portGeo, portMat);
        port.position.set(0, -h / 2 - 0.0006, 0);
        group.add(port);
    }

    addIPhoneXFrontScreen(group, w, h, d) {
        // Màn hình OLED viền mỏng với hình nền chính thức iPhone X
        const screenGeo = new THREE.PlaneGeometry(w * 0.955, h * 0.955);
        const wallpaperTex = this.textureLoader.load('/images/iphone-x/screen-wallpaper.jpg?v=2');
        wallpaperTex.colorSpace = THREE.SRGBColorSpace;
        wallpaperTex.anisotropy = Math.min(this.renderer.capabilities.getMaxAnisotropy(), 8);
        const screenMat = new THREE.MeshStandardMaterial({
            map: wallpaperTex,
            roughness: 0.12,
            metalness: 0.10
        });
        const screenMesh = new THREE.Mesh(screenGeo, screenMat);
        screenMesh.rotation.y = Math.PI;
        screenMesh.position.z = -d / 2 - 0.0020;
        group.add(screenMesh);

        // Tai thỏ đặc trưng iPhone X (The Notch)
        const notchCanvas = document.createElement('canvas');
        notchCanvas.width = 512;
        notchCanvas.height = 140;
        const nctx = notchCanvas.getContext('2d');
        nctx.fillStyle = '#050507';
        nctx.beginPath();
        nctx.moveTo(90, 0);
        nctx.lineTo(422, 0);
        nctx.quadraticCurveTo(422, 70, 380, 70);
        nctx.lineTo(132, 70);
        nctx.quadraticCurveTo(90, 70, 90, 0);
        nctx.fill();

        // Khe loa thoại và camera trước trong tai thỏ
        nctx.fillStyle = '#22242a';
        nctx.fillRect(206, 20, 100, 10);
        nctx.fillStyle = '#080c14';
        nctx.beginPath();
        nctx.arc(170, 25, 7, 0, Math.PI * 2);
        nctx.arc(335, 25, 5, 0, Math.PI * 2);
        nctx.fill();

        const notchTexture = new THREE.CanvasTexture(notchCanvas);
        notchTexture.colorSpace = THREE.SRGBColorSpace;
        const notchGeo = new THREE.PlaneGeometry(w * 0.58, h * 0.048);
        const notchMat = new THREE.MeshBasicMaterial({
            map: notchTexture,
            transparent: true
        });
        const notchMesh = new THREE.Mesh(notchGeo, notchMat);
        notchMesh.rotation.y = Math.PI;
        notchMesh.position.set(0, h * 0.468, -d / 2 - 0.0022);
        group.add(notchMesh);
    }

    // ==================================================================================
    // TẠO MÔ HÌNH IPHONE 15 PRO CHÂN THỰC 100% NHƯ HÌNH ẢNH MẪU CỦA NGƯỜI DÙNG
    // ==================================================================================
   createPhotorealisticIPhone15Pro(phoneSlug) {
    if (this.phoneMesh) {
        this.phoneGroup.remove(this.phoneMesh);
        this.phoneMesh = null;
    }

    this.phoneMeshUsesRotatedAxes = false;
    this.isIPhoneX = false;
    this.options.phoneSlug = phoneSlug;

    const group = new THREE.Group();
    group.name = "Phone_Model_Group";

    const modelSpecs = {
        'iphone-13-prm': { width: 0.0781, height: 0.1608, depth: 0.00765, radius: 0.0090, camX: -0.0160, camY: 0.0560, camW: 0.0370, camH: 0.0390, camR: 0.0080 },
        'iphone-14-prm': { width: 0.0776, height: 0.1607, depth: 0.00785, radius: 0.0090, camX: -0.0156, camY: 0.0566, camW: 0.0350, camH: 0.0365, camR: 0.0080 },
        'iphone-15-pro-max': { width: 0.0767, height: 0.1599, depth: 0.00825, radius: 0.0092, camX: -0.0157, camY: 0.0565, camW: 0.0380, camH: 0.0400, camR: 0.0080 },
        'iphone-15-pro': { width: 0.0706, height: 0.1466, depth: 0.00825, radius: 0.0092, camX: -0.0140, camY: 0.0515, camW: 0.0340, camH: 0.0350, camR: 0.0075 },
        'iphone-16-pro-max': { width: 0.0776, height: 0.1630, depth: 0.00825, radius: 0.0095, camX: -0.0156, camY: 0.0575, camW: 0.0380, camH: 0.0400, camR: 0.0085 },
        'iphone-17-prm': { width: 0.0776, height: 0.1630, depth: 0.00825, radius: 0.0095, camX: -0.0150, camY: 0.0573, camW: 0.0320, camH: 0.0365, camR: 0.0085 },
        'iphone-18-prm': { width: 0.0776, height: 0.1630, depth: 0.00825, radius: 0.0095, camX: -0.0156, camY: 0.0576, camW: 0.0320, camH: 0.0365, camR: 0.0085 }
    };
    const isMax = phoneSlug.includes('max') || phoneSlug.includes('prm');
    const spec = modelSpecs[phoneSlug] || (isMax ? modelSpecs['iphone-14-prm'] : modelSpecs['iphone-15-pro']);
    const { width, height, depth, radius, camX: bumpX, camY: bumpY, camW: bumpW, camH: bumpH, camR: bumpR } = spec;

    this.phoneDimensions = {
        width,
        height,
        depth,
        radius
    };

    // 1. Khung viền kim loại.
    const frameShape = this.createRoundedRectShape(
        width,
        height,
        radius
    );

    const bevelSize = 0.0016;
    const bevelThickness = 0.0016;
    const extrudeSettings = {
        depth: Math.max(0.001, depth - 2 * bevelThickness),
        bevelEnabled: true,
        bevelSegments: 8,
        steps: 1,
        bevelSize: bevelSize,
        bevelThickness: bevelThickness
    };

    const frameGeo = new THREE.ExtrudeGeometry(
        frameShape,
        extrudeSettings
    );

    frameGeo.center();

    this.phoneBodyMaterial = new THREE.MeshPhysicalMaterial({
        color: 0xc5b8a5,
        metalness: 0.90,
        roughness: 0.26,
        clearcoat: 0.35,
        clearcoatRoughness: 0.1,
        name: "Titanium_Frame_Mat"
    });

    this.frameMesh = new THREE.Mesh(
        frameGeo,
        this.phoneBodyMaterial
    );

    group.add(this.frameMesh);

    // 2. Các nút bấm vật lý.
    this.addPhysicalButtons(
        group,
        width,
        height,
        depth
    );

    // 3. Mặt lưng kính.
    const backGlassGeo = new THREE.PlaneGeometry(
        width * 0.965,
        height * 0.965
    );

    const appleLogoTexture = this.generateAppleLogoTexture(
        0xd2c6b4
    );

    this.backGlassMaterial = new THREE.MeshPhysicalMaterial({
        color: 0xd2c6b4,
        map: appleLogoTexture,
        roughness: 0.40,
        metalness: 0.16,
        clearcoat: 0.65,
        clearcoatRoughness: 0.15
    });

    const backGlassMesh = new THREE.Mesh(
        backGlassGeo,
        this.backGlassMaterial
    );

    backGlassMesh.position.z = depth / 2 + 0.0001;
    group.add(backGlassMesh);

    // 4. Màn hình phía trước.
    const screenGeo = new THREE.PlaneGeometry(
        width * 0.96,
        height * 0.96
    );

    const screenMat = new THREE.MeshStandardMaterial({
        color: 0x050505,
        roughness: 0.05,
        metalness: 0.95
    });

    const screenMesh = new THREE.Mesh(
        screenGeo,
        screenMat
    );

    screenMesh.rotation.y = Math.PI;
    screenMesh.position.z = -depth / 2 - 0.0001;

    group.add(screenMesh);

    // 5. Cụm camera.
    const bumpShape = this.createRoundedRectShape(
        bumpW,
        bumpH,
        bumpR
    );

    const bumpGeo = new THREE.ExtrudeGeometry(
        bumpShape,
        {
            depth: 0.0014,
            bevelEnabled: true,
            bevelSegments: 4,
            bevelSize: 0.0004,
            bevelThickness: 0.0004
        }
    );

    bumpGeo.center();

    const camBumpMat = new THREE.MeshPhysicalMaterial({
        color: 0xc8bcab,
        roughness: 0.20,
        metalness: 0.45,
        clearcoat: 0.95,
        clearcoatRoughness: 0.08
    });

    const camBump = new THREE.Mesh(
        bumpGeo,
        camBumpMat
    );

    camBump.position.set(
        bumpX,
        bumpY,
        depth / 2 + 0.0011
    );

    group.add(camBump);

    // Lưu thông số camera để tạo lỗ khoét trên ốp chuẩn xác
    this.cameraPlateauInfo = {
        x: bumpX,
        y: bumpY,
        width: bumpW,
        height: bumpH,
        radius: bumpR
    };

    // 6. Ba ống kính camera.
    const cameraPositions = [
        {
            x: bumpX - bumpW * 0.22,
            y: bumpY + bumpH * 0.23
        },
        {
            x: bumpX - bumpW * 0.22,
            y: bumpY - bumpH * 0.23
        },
        {
            x: bumpX + bumpW * 0.22,
            y: bumpY
        }
    ];

    cameraPositions.forEach(pos => {
        const ringGeo = new THREE.CylinderGeometry(
            0.0092,
            0.0092,
            0.0028,
            36
        );

        const ringMat = new THREE.MeshStandardMaterial({
            color: 0xd8c8b0,
            roughness: 0.15,
            metalness: 0.95
        });

        const ringMesh = new THREE.Mesh(
            ringGeo,
            ringMat
        );

        ringMesh.rotation.x = Math.PI / 2;
        ringMesh.position.set(
            pos.x,
            pos.y,
            depth / 2 + 0.0024
        );

        group.add(ringMesh);

        const innerBezelGeo = new THREE.CylinderGeometry(
            0.0076,
            0.0076,
            0.0030,
            32
        );

        const innerBezelMat = new THREE.MeshStandardMaterial({
            color: 0x121214,
            roughness: 0.85
        });

        const innerMesh = new THREE.Mesh(
            innerBezelGeo,
            innerBezelMat
        );

        innerMesh.rotation.x = Math.PI / 2;
        innerMesh.position.set(
            pos.x,
            pos.y,
            depth / 2 + 0.0025
        );

        group.add(innerMesh);

        const lensGlassGeo = new THREE.SphereGeometry(
            0.0062,
            32,
            16,
            0,
            Math.PI * 2,
            0,
            Math.PI / 2
        );

        const lensGlassMat = new THREE.MeshPhysicalMaterial({
            color: 0x121426,
            roughness: 0.02,
            metalness: 0.35,
            transmission: 0.25,
            clearcoat: 1.0,
            clearcoatRoughness: 0.05
        });

        const lensGlass = new THREE.Mesh(
            lensGlassGeo,
            lensGlassMat
        );

        lensGlass.position.set(
            pos.x,
            pos.y,
            depth / 2 + 0.0028
        );

        group.add(lensGlass);
    });

    // 7. Đèn Flash.
    const flashGeo = new THREE.CylinderGeometry(
        0.0035,
        0.0035,
        0.0015,
        24
    );

    const flashMat = new THREE.MeshStandardMaterial({
        color: 0xfffae6,
        roughness: 0.2,
        metalness: 0.3
    });

    const flash = new THREE.Mesh(
        flashGeo,
        flashMat
    );

    flash.rotation.x = Math.PI / 2;
    flash.position.set(
        bumpX + bumpW * 0.22,
        bumpY + bumpH * 0.28,
        depth / 2 + 0.0022
    );

    group.add(flash);

    // 8. Cảm biến LiDAR.
    const lidarGeo = new THREE.CylinderGeometry(
        0.0036,
        0.0036,
        0.0015,
        24
    );

    const lidarMat = new THREE.MeshStandardMaterial({
        color: 0x161618,
        roughness: 0.9,
        metalness: 0.1
    });

    const lidar = new THREE.Mesh(
        lidarGeo,
        lidarMat
    );

    lidar.rotation.x = Math.PI / 2;
    lidar.position.set(
        bumpX + bumpW * 0.22,
        bumpY - bumpH * 0.28,
        depth / 2 + 0.0022
    );

    group.add(lidar);

    // 9. Lỗ Micro.
    const micGeo = new THREE.CylinderGeometry(
        0.0009,
        0.0009,
        0.0016,
        16
    );

    const micMat = new THREE.MeshBasicMaterial({
        color: 0x050505
    });

    const mic = new THREE.Mesh(
        micGeo,
        micMat
    );

    mic.rotation.x = Math.PI / 2;
    mic.position.set(
        bumpX,
        bumpY - bumpH * 0.28,
        depth / 2 + 0.0022
    );

    group.add(mic);

    group.rotation.set(0, 0, 0);
    group.position.set(0, 0, 0);

    this.phoneMesh = group;
    this.phoneGroup.add(this.phoneMesh);

    this.phoneModelBaseSize = new THREE.Vector3(
        width,
        height,
        depth
    );

    this.phoneModelBaseScale = this.phoneMesh.scale.clone();

    console.log(`Đã tạo mô hình dự phòng: ${phoneSlug}`);
}

    // ==================================================================================
    // TẠO MÔ HÌNH IPHONE 11 CHÂN THỰC (CỤM 2 CAMERA VUÔNG, VIỀN NHÔM BO CONG)
    // ==================================================================================
    createPhotorealisticIPhone11(colorHex = '#c7d8ca', phoneSlug = 'iphone-11') {
        if (this.phoneMesh) {
            this.phoneGroup.remove(this.phoneMesh);
            this.phoneMesh = null;
        }

        this.phoneMeshUsesRotatedAxes = false;
        this.isIPhoneX = false;
        this.options.phoneSlug = phoneSlug;

        const group = new THREE.Group();
        group.name = `Phone_Model_Group_${phoneSlug}`;

        const modelSpecs = {
            'iphone-11': { width: 0.0757, height: 0.1509, depth: 0.0083, radius: 0.0095, cameraWidth: 0.02318, cameraHeight: 0.02664 },
            'iphone-13': { width: 0.0715, height: 0.1467, depth: 0.00765, radius: 0.0090, cameraWidth: 0.0305, cameraHeight: 0.0325 }
        };
        const { width, height, depth, radius, cameraWidth: bumpW, cameraHeight: bumpH } =
            modelSpecs[phoneSlug] || modelSpecs['iphone-11'];

        this.phoneDimensions = { width, height, depth, radius };

        // 1. Khung nhôm anodized bo cong mượt mà
        const frameShape = this.createRoundedRectShape(width, height, radius);
        const extrudeSettings = {
            depth: depth,
            bevelEnabled: true,
            bevelSegments: 8,
            steps: 1,
            bevelSize: 0.0022,
            bevelThickness: 0.0022
        };
        const frameGeo = new THREE.ExtrudeGeometry(frameShape, extrudeSettings);
        frameGeo.center();

        this.phoneBodyMaterial = new THREE.MeshPhysicalMaterial({
            color: 0xb5c9b9,
            metalness: 0.75,
            roughness: 0.35,
            clearcoat: 0.30,
            clearcoatRoughness: 0.15,
            name: "IPhone11_Aluminium_Frame"
        });
        this.frameMesh = new THREE.Mesh(frameGeo, this.phoneBodyMaterial);
        group.add(this.frameMesh);

        // Nút bấm vật lý
        this.addPhysicalButtons(group, width, height, depth);

        // 2. Mặt lưng kính bóng bẩy với logo Apple ở chính giữa
        const backGlassGeo = new THREE.PlaneGeometry(width * 0.965, height * 0.965);
        this.backGlassMaterial = new THREE.MeshPhysicalMaterial({
            color: 0xc7d8ca,
            roughness: 0.08,
            metalness: 0.06,
            clearcoat: 1.0,
            clearcoatRoughness: 0.03,
            transmission: 0.04,
            ior: 1.52,
            envMapIntensity: 2.0,
            name: "IPhone11_Back_Glass"
        });
        const backGlassMesh = new THREE.Mesh(backGlassGeo, this.backGlassMaterial);
        backGlassMesh.position.z = depth / 2 + 0.0020;
        group.add(backGlassMesh);

        // 3. Màn hình trước Liquid Retina HD có tai thỏ
        const screenGeo = new THREE.PlaneGeometry(width * 0.955, height * 0.955);
        const screenMat = new THREE.MeshStandardMaterial({
            color: 0x050505,
            roughness: 0.05,
            metalness: 0.92
        });
        const screenMesh = new THREE.Mesh(screenGeo, screenMat);
        screenMesh.rotation.y = Math.PI;
        screenMesh.position.z = -depth / 2 - 0.0020;
        group.add(screenMesh);

        // 4. Cụm camera vuông bo góc chứa 2 mắt kính dọc lớn (Dual Camera Plateau)
        const bumpR = 0.0080;
        const bumpX = phoneSlug === 'iphone-11' ? -0.01964 : -width * 0.260;
        const bumpY = phoneSlug === 'iphone-11' ? 0.05583 : height * 0.340;

        this.cameraPlateauInfo = {
            x: bumpX,
            y: bumpY,
            width: bumpW + 0.0016,
            height: bumpH + 0.0016,
            radius: bumpR + 0.0006
        };

        const bumpShape = this.createRoundedRectShape(bumpW, bumpH, bumpR);
        const bumpGeo = new THREE.ExtrudeGeometry(bumpShape, {
            depth: 0.0014,
            bevelEnabled: true,
            bevelSegments: 4,
            bevelSize: 0.0008,
            bevelThickness: 0.0008
        });
        bumpGeo.center();

        const camPlateauMat = new THREE.MeshPhysicalMaterial({
            color: 0xb9cbbe,
            roughness: 0.12,
            metalness: 0.15,
            clearcoat: 0.85
        });
        const camPlateau = new THREE.Mesh(bumpGeo, camPlateauMat);
        camPlateau.position.set(bumpX, bumpY, depth / 2 + 0.0026);
        group.add(camPlateau);

        // Hai ống kính lớn (Top 12MP Wide, Bottom 12MP Ultra-Wide)
        const lenses = phoneSlug === 'iphone-13'
            ? [
                { x: bumpX - bumpW * 0.18, y: bumpY + bumpH * 0.18 },
                { x: bumpX + bumpW * 0.18, y: bumpY - bumpH * 0.18 }
            ]
            : [
                { x: bumpX - bumpW * 0.14, y: bumpY + bumpH * 0.22 },
                { x: bumpX - bumpW * 0.14, y: bumpY - bumpH * 0.22 }
            ];

        lenses.forEach(pos => {
            const ringGeo = new THREE.CylinderGeometry(0.0062, 0.0062, 0.0012, 32);
            const ringMat = new THREE.MeshStandardMaterial({
                color: 0xa8baa9,
                roughness: 0.2,
                metalness: 0.9
            });
            const ring = new THREE.Mesh(ringGeo, ringMat);
            ring.rotation.x = Math.PI / 2;
            ring.position.set(pos.x, pos.y, depth / 2 + 0.0034);
            group.add(ring);

            const lensGeo = new THREE.SphereGeometry(0.0042, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2);
            const lensMat = new THREE.MeshPhysicalMaterial({
                color: 0x090a14,
                roughness: 0.02,
                transmission: 0.35,
                ior: 1.77,
                clearcoat: 1.0
            });
            const lens = new THREE.Mesh(lensGeo, lensMat);
            lens.position.set(pos.x, pos.y, depth / 2 + 0.0040);
            group.add(lens);
        });

        // Đèn Flash True Tone ở bên phải
        const flashGeo = new THREE.CylinderGeometry(0.0024, 0.0024, 0.0008, 20);
        const flashMat = new THREE.MeshStandardMaterial({ color: 0xfffae6, roughness: 0.2 });
        const flash = new THREE.Mesh(flashGeo, flashMat);
        flash.rotation.x = Math.PI / 2;
        flash.position.set(
            bumpX + bumpW * 0.24,
            bumpY + bumpH * 0.22,
            depth / 2 + 0.0032
        );
        group.add(flash);

        group.rotation.set(0, 0, 0);
        group.position.set(0, 0, 0);

        this.phoneMesh = group;
        this.phoneGroup.add(this.phoneMesh);
        this.phoneModelBaseSize = new THREE.Vector3(width, height, depth);
        this.phoneModelBaseScale = this.phoneMesh.scale.clone();
        console.log(`Đã tạo mô hình 3D ${phoneSlug}`);
    }

    // Thêm các nút bấm vật lý (Power bên -X, Action & Volume bên +X khi nhìn mặt lưng)
    addPhysicalButtons(group, w, h, d) {
        const btnMat = this.phoneBodyMaterial;

        const powerGeo = new THREE.BoxGeometry(0.0012, 0.016, 0.0022);
        const powerBtn = new THREE.Mesh(powerGeo, btnMat);
        powerBtn.position.set(-w / 2 - 0.0006, h * 0.16, 0);
        group.add(powerBtn);

        const actionGeo = new THREE.BoxGeometry(0.0012, 0.0075, 0.0022);
        const actionBtn = new THREE.Mesh(actionGeo, btnMat);
        actionBtn.position.set(w / 2 + 0.0006, h * 0.29, 0);
        group.add(actionBtn);

        const volUpGeo = new THREE.BoxGeometry(0.0012, 0.012, 0.0022);
        const volUpBtn = new THREE.Mesh(volUpGeo, btnMat);
        volUpBtn.position.set(w / 2 + 0.0006, h * 0.21, 0);
        group.add(volUpBtn);

        const volDownGeo = new THREE.BoxGeometry(0.0012, 0.012, 0.0022);
        const volDownBtn = new THREE.Mesh(volDownGeo, btnMat);
        volDownBtn.position.set(w / 2 + 0.0006, h * 0.12, 0);
        group.add(volDownBtn);
    }

    // ==================================================================================
    // TẠO MÔ HÌNH XIAOMI REDMI NOTE 10 PRO CHUẨN XÁC (CỤM CAMERA 108MP 2 TẦNG ĐẶC TRƯNG)
    // ==================================================================================
    createPhotorealisticRedmiNote10Pro(colorHex = '#83a4d4') {
        if (this.phoneMesh) {
            this.phoneGroup.remove(this.phoneMesh);
            this.phoneMesh = null;
        }

        this.phoneMeshUsesRotatedAxes = false;
        this.isIPhoneX = false;
        this.options.phoneSlug = 'redmi-note-10-pro';

        const group = new THREE.Group();
        group.name = 'Phone_Model_Group_RedmiNote10Pro';

        const width = 0.0765;
        const height = 0.1640;
        const depth = 0.0081;
        const radius = 0.0090;

        this.phoneDimensions = { width, height, depth, radius };

        // 1. Khung viền polycarbonate/kim loại bo cong chuẩn công nghệ
        const bevelSize = 0.0016;
        const bevelThickness = 0.0016;
        const frameShape = this.createRoundedRectShape(width, height, radius);
        const frameGeo = new THREE.ExtrudeGeometry(frameShape, {
            depth: Math.max(0.001, depth - 2 * bevelThickness),
            bevelEnabled: true,
            bevelSegments: 8,
            steps: 1,
            bevelSize: bevelSize,
            bevelThickness: bevelThickness
        });
        frameGeo.center();

        const intColor = parseInt(colorHex.replace('#', '0x'), 16);
        this.phoneBodyMaterial = new THREE.MeshPhysicalMaterial({
            color: colorHex,
            metalness: 0.82,
            roughness: 0.28,
            clearcoat: 0.40,
            clearcoatRoughness: 0.12,
            name: 'Redmi_Frame_Mat'
        });
        this.frameMesh = new THREE.Mesh(frameGeo, this.phoneBodyMaterial);
        group.add(this.frameMesh);

        // 2. Nút bấm vật lý (Redmi Note 10 Pro có cụm phím âm lượng và phím nguồn tích hợp vân tay ở cạnh phải)
        const btnMat = this.phoneBodyMaterial;
        // Phím nguồn / vân tay (Cạnh phải)
        const powerGeo = new THREE.BoxGeometry(0.0012, 0.016, 0.0018);
        const powerBtn = new THREE.Mesh(powerGeo, btnMat);
        powerBtn.position.set(width / 2 + 0.0006, height * 0.08, 0);
        group.add(powerBtn);

        // Phím âm lượng liền (Cạnh phải, phía trên phím nguồn)
        const volGeo = new THREE.BoxGeometry(0.0012, 0.026, 0.0018);
        const volBtn = new THREE.Mesh(volGeo, btnMat);
        volBtn.position.set(width / 2 + 0.0006, height * 0.22, 0);
        group.add(volBtn);

        // 3. Mặt lưng kính bóng bẩy với logo Redmi
        const backGlassGeo = new THREE.PlaneGeometry(width * 0.97, height * 0.97);
        const redmiTexture = this.generateRedmiLogoTexture(intColor);
        this.backGlassMaterial = new THREE.MeshPhysicalMaterial({
            color: colorHex,
            map: redmiTexture,
            roughness: 0.15,
            metalness: 0.20,
            clearcoat: 0.90,
            clearcoatRoughness: 0.08,
            transmission: 0.08,
            ior: 1.52,
            name: 'Redmi_Back_Glass'
        });
        const backGlassMesh = new THREE.Mesh(backGlassGeo, this.backGlassMaterial);
        backGlassMesh.position.z = depth / 2 + 0.0001;
        group.add(backGlassMesh);

        // 4. Màn hình AMOLED phía trước với nốt ruồi DotDisplay siêu nhỏ
        const screenGeo = new THREE.PlaneGeometry(width * 0.965, height * 0.965);
        const screenMat = new THREE.MeshStandardMaterial({
            color: 0x050505,
            roughness: 0.04,
            metalness: 0.95
        });
        const screenMesh = new THREE.Mesh(screenGeo, screenMat);
        screenMesh.rotation.y = Math.PI;
        screenMesh.position.z = -depth / 2 - 0.0001;
        group.add(screenMesh);

        // Punch-hole camera trước ở chính giữa trên cùng
        const punchGeo = new THREE.CircleGeometry(0.0016, 32);
        const punchMat = new THREE.MeshBasicMaterial({ color: 0x111111 });
        const punchMesh = new THREE.Mesh(punchGeo, punchMat);
        punchMesh.rotation.y = Math.PI;
        punchMesh.position.set(0, height * 0.44, -depth / 2 - 0.00015);
        group.add(punchMesh);

        // 5. CỤM CAMERA REDMI NOTE 10 PRO (Thiết kế 2 tầng đặc trưng: 108MP ở trên, 3 camera phụ ở dưới)
        const camX = -0.0210;
        const camY = 0.0520;
        const camW = 0.0280;
        const camH = 0.0460;
        const camR = 0.0080;

        this.cameraPlateauInfo = {
            x: camX,
            y: camY,
            width: camW,
            height: camH,
            radius: camR
        };

        // Tầng 1: Đế nền đen rộng (chứa đèn Flash & cảm biến bên phải)
        const bumpShape = this.createRoundedRectShape(camW, camH, camR);
        const bumpGeo = new THREE.ExtrudeGeometry(bumpShape, {
            depth: 0.0010,
            bevelEnabled: true,
            bevelSegments: 4,
            bevelSize: 0.0003,
            bevelThickness: 0.0003
        });
        bumpGeo.center();
        const bumpMat = new THREE.MeshPhysicalMaterial({
            color: 0x0e1013,
            roughness: 0.14,
            metalness: 0.65,
            clearcoat: 1.0,
            clearcoatRoughness: 0.05
        });
        const camBump = new THREE.Mesh(bumpGeo, bumpMat);
        camBump.position.set(camX, camY, depth / 2 + 0.0005);
        group.add(camBump);

        // Khối camera 2 tầng lệch trái (giống hệt ảnh thật Redmi Note 10 Pro):
        // - Nửa trên màu xám bạc (ống kính 108MP)
        // - Nửa dưới màu đen bóng (2 ống kính nhỏ ngang + 1 ống kính lớn dưới)
        const islandX = camX - camW * 0.14;
        const islandW = camW * 0.64;

        // Tầng bạc trên cùng
        const silverShape = this.createRoundedRectShape(islandW, camH * 0.30, 0.0030);
        const silverGeo = new THREE.ExtrudeGeometry(silverShape, { depth: 0.0010, bevelEnabled: true, bevelSegments: 3, bevelSize: 0.0002, bevelThickness: 0.0002 });
        silverGeo.center();
        const silverPlateMat = new THREE.MeshStandardMaterial({ color: 0x9fa6ad, roughness: 0.32, metalness: 0.72 });
        const silverPlate = new THREE.Mesh(silverGeo, silverPlateMat);
        silverPlate.position.set(islandX, camY + camH * 0.30, depth / 2 + 0.0014);
        group.add(silverPlate);

        // Khối đen phía dưới tầng bạc
        const darkIslandShape = this.createRoundedRectShape(islandW, camH * 0.60, 0.0030);
        const darkIslandGeo = new THREE.ExtrudeGeometry(darkIslandShape, { depth: 0.0010, bevelEnabled: true, bevelSegments: 3, bevelSize: 0.0002, bevelThickness: 0.0002 });
        darkIslandGeo.center();
        const darkIslandMat = new THREE.MeshPhysicalMaterial({ color: 0x131518, roughness: 0.15, metalness: 0.55, clearcoat: 0.9 });
        const darkIsland = new THREE.Mesh(darkIslandGeo, darkIslandMat);
        darkIsland.position.set(islandX, camY - camH * 0.14, depth / 2 + 0.0014);
        group.add(darkIsland);

        const ringMat = new THREE.MeshStandardMaterial({ color: 0x454a50, roughness: 0.25, metalness: 0.85 });
        const lensGlassMat = new THREE.MeshPhysicalMaterial({
            color: 0x071322,
            roughness: 0.04,
            metalness: 0.85,
            clearcoat: 1.0,
            clearcoatRoughness: 0.02
        });

        // Ống kính 108MP chính trên tầng bạc
        const topLensY = camY + camH * 0.30;
        const mainRing = new THREE.Mesh(new THREE.CylinderGeometry(0.0056, 0.0056, 0.0010, 32), ringMat);
        mainRing.rotation.x = Math.PI / 2;
        mainRing.position.set(islandX, topLensY, depth / 2 + 0.0021);
        group.add(mainRing);

        const mainLens = new THREE.Mesh(new THREE.CylinderGeometry(0.0040, 0.0040, 0.0011, 32), lensGlassMat);
        mainLens.rotation.x = Math.PI / 2;
        mainLens.position.set(islandX, topLensY, depth / 2 + 0.0022);
        group.add(mainLens);

        // 2 ống kính nhỏ nằm ngang ở hàng giữa
        const midY = camY - camH * 0.02;
        for (const dx of [-0.0042, 0.0042]) {
            const sr = new THREE.Mesh(new THREE.CylinderGeometry(0.0025, 0.0025, 0.0008, 24), ringMat);
            sr.rotation.x = Math.PI / 2;
            sr.position.set(islandX + dx, midY, depth / 2 + 0.0021);
            group.add(sr);

            const sg = new THREE.Mesh(new THREE.CylinderGeometry(0.0018, 0.0018, 0.0009, 24), lensGlassMat);
            sg.rotation.x = Math.PI / 2;
            sg.position.set(islandX + dx, midY, depth / 2 + 0.0022);
            group.add(sg);
        }

        // 1 ống kính lớn ở hàng dưới cùng
        const botY = camY - camH * 0.27;
        const botRing = new THREE.Mesh(new THREE.CylinderGeometry(0.0048, 0.0048, 0.0009, 32), ringMat);
        botRing.rotation.x = Math.PI / 2;
        botRing.position.set(islandX, botY, depth / 2 + 0.0021);
        group.add(botRing);

        const botLens = new THREE.Mesh(new THREE.CylinderGeometry(0.0034, 0.0034, 0.0010, 32), lensGlassMat);
        botLens.rotation.x = Math.PI / 2;
        botLens.position.set(islandX, botY, depth / 2 + 0.0022);
        group.add(botLens);

        // Đèn Flash LED + điểm đỏ cảm biến ở dải đen bên phải
        const flashX = camX + camW * 0.30;
        const flash = new THREE.Mesh(
            new THREE.CylinderGeometry(0.0016, 0.0016, 0.0006, 16),
            new THREE.MeshStandardMaterial({ color: 0xfff5cc, roughness: 0.25, emissive: 0xffeedd, emissiveIntensity: 0.4 })
        );
        flash.rotation.x = Math.PI / 2;
        flash.position.set(flashX, camY + camH * 0.10, depth / 2 + 0.0013);
        group.add(flash);

        // Cổng USB-C + loa ở cạnh dưới & jack 3.5mm ở cạnh trên
        const portMat = new THREE.MeshStandardMaterial({ color: 0x101214, roughness: 0.4, metalness: 0.7 });
        const usbc = new THREE.Mesh(new THREE.BoxGeometry(0.009, 0.0015, 0.003), portMat);
        usbc.position.set(0, -height / 2 - 0.0002, 0);
        group.add(usbc);

        const jack = new THREE.Mesh(new THREE.CylinderGeometry(0.0018, 0.0018, 0.0015, 16), portMat);
        jack.position.set(-width * 0.25, height / 2 + 0.0002, 0);
        group.add(jack);

        group.rotation.set(0, 0, 0);
        group.position.set(0, 0, 0);

        this.phoneMesh = group;
        this.phoneGroup.add(this.phoneMesh);
        this.phoneModelBaseSize = new THREE.Vector3(width, height, depth);
        this.phoneModelBaseScale = this.phoneMesh.scale.clone();
        console.log(`Đã tạo mô hình 3D Xiaomi Redmi Note 10 Pro chuẩn xác.`);
    }

    // ==================================================================================
    // XÂY DỰNG ỐP LƯNG 3D ÔM SÁT VỚI LỖ KHOÉT CAMERA CHUẨN XÁC (KHÔNG BỊ HỘP CARTON!)
    // ==================================================================================
    getPhoneStructuralSpec(phoneSlug) {
        const slug = String(phoneSlug || '').trim().toLowerCase();
        const specs = {
            'iphone-x': {
                cornerRadius: 0.0109,
                sideOpeningHalfDepth: { buttons: 0.0027, bottomPort: 0.0027, speakers: 0.0024 },
                buttons: [
                    { side: '-x', y: 0.0240, h: 0.0175 },
                    { side: '+x', y: 0.0495, h: 0.0070 },
                    { side: '+x', y: 0.0365, h: 0.0118 },
                    { side: '+x', y: 0.0233, h: 0.0118 }
                ],
                ports: { bottomPort: [0.0, 0.0120], speakers: [[-0.0175, 0.0110], [0.0175, 0.0110]] }
            },
            'iphone-11': {
                cornerRadius: 0.0120,
                buttons: [
                    { side: '-x', y: 0.0328, h: 0.0180 },
                    { side: '+x', y: 0.0520, h: 0.0072 },
                    { side: '+x', y: 0.0394, h: 0.0122 },
                    { side: '+x', y: 0.0262, h: 0.0122 }
                ],
                ports: { bottomPort: [0.0, 0.0120], speakers: [[-0.0175, 0.0120], [0.0165, 0.0100]] }
            },
            'iphone-11-prm': {
                cornerRadius: 0.0128,
                buttons: [
                    { side: '-x', y: 0.0336, h: 0.0192 },
                    { side: '+x', y: 0.0547, h: 0.0075 },
                    { side: '+x', y: 0.0412, h: 0.0125 },
                    { side: '+x', y: 0.0262, h: 0.0125 }
                ],
                ports: { bottomPort: [0.0, 0.0120], speakers: [[-0.0185, 0.0130], [0.0170, 0.0105]] }
            },
            'iphone-12': {
                cornerRadius: 0.0108,
                buttons: [
                    { side: '-x', y: 0.0242, h: 0.0180 },
                    { side: '+x', y: 0.0440, h: 0.0070 },
                    { side: '+x', y: 0.0308, h: 0.0115 },
                    { side: '+x', y: 0.0180, h: 0.0115 }
                ],
                ports: { bottomPort: [0.0, 0.0120], speakers: [[-0.0170, 0.0120], [0.0155, 0.0095]] }
            },
            'iphone-12-prm': {
                cornerRadius: 0.0107,
                buttons: [
                    { side: '-x', y: 0.0352, h: 0.0185 },
                    { side: '+x', y: 0.0540, h: 0.0072 },
                    { side: '+x', y: 0.0421, h: 0.0122 },
                    { side: '+x', y: 0.0282, h: 0.0122 }
                ],
                ports: { bottomPort: [0.0, 0.0120], speakers: [[-0.0185, 0.0130], [0.0170, 0.0105]] }
            },
            'iphone-13': {
                cornerRadius: 0.0097,
                buttons: [
                    { side: '-x', y: 0.0273, h: 0.0182 },
                    { side: '+x', y: 0.0482, h: 0.0070 },
                    { side: '+x', y: 0.0345, h: 0.0118 },
                    { side: '+x', y: 0.0212, h: 0.0118 }
                ],
                ports: { bottomPort: [0.0, 0.0120], speakers: [[-0.0170, 0.0120], [0.0155, 0.0095]] }
            },
            'iphone-13-prm': {
                cornerRadius: 0.0114,
                buttons: [
                    { side: '-x', y: 0.0300, h: 0.0180 },
                    { side: '+x', y: 0.0481, h: 0.0068 },
                    { side: '+x', y: 0.0350, h: 0.0120 },
                    { side: '+x', y: 0.0215, h: 0.0120 }
                ],
                ports: { bottomPort: [0.0, 0.0120], speakers: [[-0.0185, 0.0135], [0.0165, 0.0105]] }
            },
            'iphone-14-prm': {
                cornerRadius: 0.0120,
                buttons: [
                    { side: '-x', y: 0.0249, h: 0.0186 },
                    { side: '+x', y: 0.0492, h: 0.0070 },
                    { side: '+x', y: 0.0358, h: 0.0122 },
                    { side: '+x', y: 0.0216, h: 0.0122 }
                ],
                ports: { bottomPort: [0.0, 0.0120], speakers: [[-0.0185, 0.0135], [0.0165, 0.0105]] }
            },
            'iphone-15-pro': {
                cornerRadius: 0.0109,
                buttons: [
                    { side: '-x', y: 0.0218, h: 0.0175 },
                    { side: '+x', y: 0.0443, h: 0.0074 },
                    { side: '+x', y: 0.0319, h: 0.0114 },
                    { side: '+x', y: 0.0188, h: 0.0114 }
                ],
                ports: { bottomPort: [0.0, 0.0125], speakers: [[-0.0170, 0.0120], [0.0155, 0.0095]] }
            },
            'iphone-15-pro-max': {
                cornerRadius: 0.0115,
                buttons: [
                    { side: '-x', y: 0.0260, h: 0.0182 },
                    { side: '+x', y: 0.0470, h: 0.0076 },
                    { side: '+x', y: 0.0332, h: 0.0118 },
                    { side: '+x', y: 0.0190, h: 0.0118 }
                ],
                ports: { bottomPort: [0.0, 0.0125], speakers: [[-0.0185, 0.0130], [0.0165, 0.0105]] }
            },
            'iphone-16-pro-max': {
                cornerRadius: 0.0118,
                buttons: [
                    { side: '-x', y: 0.0262, h: 0.0184 },
                    { side: '+x', y: 0.0474, h: 0.0076 },
                    { side: '+x', y: 0.0333, h: 0.0118 },
                    { side: '+x', y: 0.0191, h: 0.0118 }
                ],
                ports: { bottomPort: [0.0, 0.0125], speakers: [[-0.0185, 0.0130], [0.0165, 0.0105]] }
            },
            'iphone-17-prm': {
                cornerRadius: 0.0118,
                buttons: [
                    { side: '-x', y: 0.0263, h: 0.0184 },
                    { side: '+x', y: 0.0475, h: 0.0076 },
                    { side: '+x', y: 0.0334, h: 0.0118 },
                    { side: '+x', y: 0.0192, h: 0.0118 }
                ],
                ports: { bottomPort: [0.0, 0.0125], speakers: [[-0.0185, 0.0130], [0.0165, 0.0105]] }
            },
            'iphone-18-prm': {
                cornerRadius: 0.0126,
                buttons: [
                    { side: '-x', y: 0.0262, h: 0.0184 },
                    { side: '+x', y: 0.0473, h: 0.0078 },
                    { side: '+x', y: 0.0333, h: 0.0118 },
                    { side: '+x', y: 0.0191, h: 0.0118 }
                ],
                ports: { bottomPort: [0.0, 0.0125], speakers: [[-0.0185, 0.0130], [0.0165, 0.0105]] }
            },
            'redmi-note-10-pro': {
                cornerRadius: 0.0090,
                buttons: [
                    { side: '+x', y: 0.0131, h: 0.0175 },
                    { side: '+x', y: 0.0361, h: 0.0270 }
                ],
                ports: { bottomPort: [0.0, 0.0125], speakers: [[-0.0175, 0.0115], [0.0175, 0.0115]], topJack: [-0.0191, 0.0052] }
            }
        };
        return specs[slug] || specs['iphone-16-pro-max'];
    }

    buildSlottedPerimeterGeometry(outerW, outerH, outerR, innerW, innerH, innerR, zFront, zBack, sideOpenings, segsPerCorner = 8) {
        const ro = Math.max(0.0005, Math.min(outerR, outerW * 0.45, outerH * 0.45));
        const ri = Math.max(0.0005, Math.min(innerR, innerW * 0.45, innerH * 0.45));
        const ohw = outerW / 2, ohh = outerH / 2;
        const ihw = innerW / 2, ihh = innerH / 2;
        const limX = Math.min(ohw - ro, ihw - ri) - 0.0005;
        const limY = Math.min(ohh - ro, ihh - ri) - 0.0005;

        const edgePointsAndSpans = (edgeKey, tStart, tEnd, fixedO, fixedI, isXVar) => {
            const desc = tStart > tEnd;
            const loLim = Math.min(tStart, tEnd);
            const hiLim = Math.max(tStart, tEnd);
            const rawSpans = [];
            for (const [s0, s1, cz0, cz1] of (sideOpenings[edgeKey] || [])) {
                const c0 = Math.max(loLim + 0.0002, Math.min(hiLim - 0.0002, Math.min(s0, s1)));
                const c1 = Math.max(loLim + 0.0002, Math.min(hiLim - 0.0002, Math.max(s0, s1)));
                if (c1 - c0 > 0.0004) rawSpans.push([c0, c1, cz0, cz1]);
            }
            rawSpans.sort((a, b) => (desc ? b[0] - a[0] : a[0] - b[0]));

            const knots = [tStart];
            for (const [c0, c1] of rawSpans) {
                const a = desc ? c1 : c0;
                const b = desc ? c0 : c1;
                if (Math.abs(a - knots[knots.length - 1]) > 1e-6) knots.push(a);
                if (Math.abs(b - knots[knots.length - 1]) > 1e-6) knots.push(b);
            }
            if (Math.abs(tEnd - knots[knots.length - 1]) > 1e-6) knots.push(tEnd);

            const op = [], ip = [], wins = [];
            for (let idx = 0; idx < knots.length; idx++) {
                const tv = knots[idx];
                op.push(isXVar ? [tv, fixedO] : [fixedO, tv]);
                ip.push(isXVar ? [tv, fixedI] : [fixedI, tv]);
                if (idx < knots.length - 1) {
                    const mid = 0.5 * (tv + knots[idx + 1]);
                    let matched = null;
                    for (const [c0, c1, cz0, cz1] of rawSpans) {
                        if (c0 <= mid && mid <= c1) {
                            matched = [cz0, cz1];
                            break;
                        }
                    }
                    wins.push(matched);
                }
            }
            return { op, ip, wins };
        };

        const cornerArc = (cxo, cyo, cxi, cyi, a0, a1) => {
            const op = [], ip = [], wins = [];
            for (let s = 0; s <= segsPerCorner; s++) {
                const a = a0 + (a1 - a0) * (s / segsPerCorner);
                op.push([cxo + ro * Math.cos(a), cyo + ro * Math.sin(a)]);
                ip.push([cxi + ri * Math.cos(a), cyi + ri * Math.sin(a)]);
                if (s < segsPerCorner) wins.push(null);
            }
            return { op, ip, wins };
        };

        const sections = [
            cornerArc(ohw - ro, ohh - ro, ihw - ri, ihh - ri, 0.0, Math.PI / 2),
            edgePointsAndSpans('top', limX, -limX, ohh, ihh, true),
            cornerArc(-ohw + ro, ohh - ro, -ihw + ri, ihh - ri, Math.PI / 2, Math.PI),
            edgePointsAndSpans('left', limY, -limY, -ohw, -ihw, false),
            cornerArc(-ohw + ro, -ohh + ro, -ihw + ri, -ihh + ri, Math.PI, 1.5 * Math.PI),
            edgePointsAndSpans('bottom', -limX, limX, -ohh, -ihh, true),
            cornerArc(ohw - ro, -ohh + ro, ihw - ri, -ihh + ri, 1.5 * Math.PI, 2.0 * Math.PI),
            edgePointsAndSpans('right', -limY, limY, ohw, ihw, false)
        ];

        const outerPts = [], innerPts = [], segWins = [];
        sections.forEach((sec, idx) => {
            if (idx > 0 && sec.op.length > 1) segWins.push(null);
            outerPts.push(...sec.op);
            innerPts.push(...sec.ip);
            segWins.push(...sec.wins);
        });
        segWins.push(null);

        const pos = [], uvs = [], indices = [];
        const addQuad = (p00, p01, p11, p10) => {
            const base = pos.length / 3;
            for (const [px, py, pz] of [p00, p01, p11, p10]) {
                pos.push(px, py, pz);
                uvs.push(
                    THREE.MathUtils.clamp((px + ohw) / Math.max(outerW, 1e-6), 0, 1),
                    THREE.MathUtils.clamp((py + ohh) / Math.max(outerH, 1e-6), 0, 1)
                );
            }
            indices.push(base, base + 1, base + 2, base, base + 2, base + 3);
        };
        const emitSpan = (i0, i1, za, zb) => {
            const [ox0, oy0] = outerPts[i0], [ox1, oy1] = outerPts[i1];
            const [ix0, iy0] = innerPts[i0], [ix1, iy1] = innerPts[i1];
            addQuad([ox0, oy0, za], [ox1, oy1, za], [ox1, oy1, zb], [ox0, oy0, zb]);
            addQuad([ix1, iy1, za], [ix0, iy0, za], [ix0, iy0, zb], [ix1, iy1, zb]);
            addQuad([ox0, oy0, zb], [ox1, oy1, zb], [ix1, iy1, zb], [ix0, iy0, zb]);
            addQuad([ox1, oy1, za], [ox0, oy0, za], [ix0, iy0, za], [ix1, iy1, za]);
        };

        const n = outerPts.length;
        for (let i = 0; i < n; i++) {
            const j = (i + 1) % n;
            const win = segWins[i];
            if (!win) {
                emitSpan(i, j, zFront, zBack);
            } else {
                const cz0 = Math.max(zFront + 0.00015, win[0]);
                const cz1 = Math.min(zBack - 0.00015, win[1]);
                if (cz0 > zFront + 0.0002) emitSpan(i, j, zFront, cz0);
                if (zBack - cz1 > 0.0002) emitSpan(i, j, cz1, zBack);
                const [ox0, oy0] = outerPts[i], [ix0, iy0] = innerPts[i];
                const [ox1, oy1] = outerPts[j], [ix1, iy1] = innerPts[j];
                const prevWin = segWins[(i - 1 + n) % n];
                const nextWin = segWins[j];
                if (!prevWin) addQuad([ox0, oy0, cz0], [ix0, iy0, cz0], [ix0, iy0, cz1], [ox0, oy0, cz1]);
                if (!nextWin) addQuad([ix1, iy1, cz0], [ox1, oy1, cz0], [ox1, oy1, cz1], [ix1, iy1, cz1]);
            }
        }

        const geo = new THREE.BufferGeometry();
        geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
        geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
        geo.setIndex(indices);
        geo.computeVertexNormals();
        return geo;
    }

    buildFitted3DCase() {
        this.caseModelRequestId++;
        this.caseModelUrl = null;
        this.caseModelRequestUrl = null;
        if (this.caseMesh) {
            this.phoneGroup.remove(this.caseMesh);
            this.caseMesh.traverse(object => {
                if (object.geometry) object.geometry.dispose();
            });
        }

        const slug = String(this.options.phoneSlug || '').trim().toLowerCase();
        const dims = this.phoneDimensions || { width: 0.0706, height: 0.1466, depth: 0.00825, radius: 0.0109 };
        const cam = this.cameraPlateauInfo || { x: -0.016, y: 0.048, width: 0.035, height: 0.040, radius: 0.007 };
        const structSpec = this.getPhoneStructuralSpec(slug);

        // Đo thân máy thực tế từ GLB (không dính nút bấm lồi và không bị lệch Z mặt lưng)
        let bodyW = dims.width;
        let bodyH = dims.height;
        let bodyMinZ = -dims.depth / 2;
        let bodyMaxZ = dims.depth / 2;
        let bodyCenterX = 0;
        let bodyCenterY = 0;
        if (this.phoneMesh) {
            this.phoneGroup.updateMatrixWorld(true);
            const worldToPhone = this.phoneGroup.matrixWorld.clone().invert();
            const phoneInfo = this.getBodyBoundsInSpace(this.phoneMesh, worldToPhone);
            if (phoneInfo && phoneInfo.bodyWidth > 0.04 && phoneInfo.size.y > 0.09) {
                bodyW = phoneInfo.bodyWidth;
                bodyH = phoneInfo.size.y;
                bodyMinZ = phoneInfo.bodyMinZ;
                bodyMaxZ = phoneInfo.bodyMaxZ;
                bodyCenterX = phoneInfo.bodyCenterX;
                bodyCenterY = phoneInfo.center.y;
            }
        }
        const bodyCenterZ = (bodyMinZ + bodyMaxZ) / 2;
        const bodyDepth = Math.max(0.0055, bodyMaxZ - bodyMinZ);

        // 1. Độ dày thành ốp chuẩn công nghiệp ôm khít thân máy thực tế
        const clearance = 0.0003; // 0.3mm khe lắp chuẩn
        const wallThickness = 0.00095; // 0.95mm viền bảo vệ xung quanh
        const backThickness = 0.00090; // 0.90mm mặt lưng ốp

        const innerW = bodyW + 2 * clearance;
        const innerH = bodyH + 2 * clearance;
        const innerR = Math.max(0.002, structSpec.cornerRadius + clearance);
        const caseW = innerW + 2 * wallThickness;
        const caseH = innerH + 2 * wallThickness;
        const caseRadius = innerR + wallThickness;

        const zFrontLip = bodyMinZ + 0.00055;
        const zBackInner = bodyMaxZ + 0.00025;
        const zBackOuter = zBackInner + backThickness;

        // Cửa sổ khoét nút bấm & cổng sạc / dải loa khớp 100% từng dòng điện thoại
        const openingDepth = structSpec.sideOpeningHalfDepth || {};
        const btnWinHalfZ = openingDepth.buttons ?? Math.min(bodyDepth * 0.24, 0.00185);
        const portWinHalfZ = openingDepth.bottomPort ?? Math.min(bodyDepth * 0.28, 0.00205);
        const spkWinHalfZ = openingDepth.speakers ?? Math.min(bodyDepth * 0.22, 0.00155);
        const sideOpenings = { left: [], right: [], bottom: [], top: [] };
        for (const btn of (structSpec.buttons || [])) {
            const edgeKey = btn.side === '-x' ? 'left' : 'right';
            sideOpenings[edgeKey].push([
                btn.y - btn.h / 2,
                btn.y + btn.h / 2,
                bodyCenterZ - btnWinHalfZ,
                bodyCenterZ + btnWinHalfZ
            ]);
        }
        if (structSpec.ports?.bottomPort) {
            const [px, pw] = structSpec.ports.bottomPort;
            sideOpenings.bottom.push([px - pw / 2, px + pw / 2, bodyCenterZ - portWinHalfZ, bodyCenterZ + portWinHalfZ]);
        }
        for (const [sx, sw] of (structSpec.ports?.speakers || [])) {
            sideOpenings.bottom.push([sx - sw / 2, sx + sw / 2, bodyCenterZ - spkWinHalfZ, bodyCenterZ + spkWinHalfZ]);
        }
        if (structSpec.ports?.topJack) {
            const [jx, jw] = structSpec.ports.topJack;
            sideOpenings.top.push([jx - jw / 2, jx + jw / 2, bodyCenterZ - 0.0018, bodyCenterZ + 0.0018]);
        }

        const rimGeo = this.buildSlottedPerimeterGeometry(
            caseW, caseH, caseRadius,
            innerW, innerH, innerR,
            zFrontLip, zBackOuter,
            sideOpenings,
            8
        );

        // 2. Tạo Shape mặt lưng của ốp có LỖ KHOÉT CAMERA chuẩn xác
        const caseBackShape = this.createRoundedRectShape(caseW, caseH, caseRadius);

        const isX = (slug === 'iphone-x');
        const holeMargin = isX ? 0.0008 : 0.0012;
        const holeW = cam.width + holeMargin;
        const holeH = cam.height + holeMargin;
        const holeR = Math.max(0.002, Math.min(cam.radius + (isX ? 0.0003 : 0.0006), holeW * 0.44));
        const relCamX = cam.x - bodyCenterX;
        const relCamY = cam.y - bodyCenterY;
        const holePath = this.createRoundedRectPath(
            relCamX - holeW / 2,
            relCamY - holeH / 2,
            holeW,
            holeH,
            holeR
        );
        caseBackShape.holes.push(holePath);

        const caseBackGeo = new THREE.ExtrudeGeometry(caseBackShape, {
            depth: backThickness,
            bevelEnabled: true,
            bevelSegments: 2,
            bevelSize: 0.00018,
            bevelThickness: 0.00018
        });
        caseBackGeo.center();

        const positions = caseBackGeo.attributes.position;
        const uvs = caseBackGeo.attributes.uv;
        for (let i = 0; i < positions.count; i++) {
            uvs.setXY(
                i,
                (positions.getX(i) + caseW / 2) / caseW,
                (positions.getY(i) + caseH / 2) / caseH
            );
        }
        uvs.needsUpdate = true;

        // 3. Vật liệu ốp lưng PBR cao cấp
        this.caseMaterial = new THREE.MeshPhysicalMaterial({
            color: 0xffffff,
            roughness: 0.1,
            metalness: 0.05,
            clearcoat: 1.0,
            clearcoatRoughness: 0.05,
            transparent: true,
            opacity: 0.70,
            transmission: 0.85,
            ior: 1.5,
            map: this.caseTexture,
            polygonOffset: true,
            polygonOffsetFactor: -1.0,
            polygonOffsetUnits: -1.0
        });
        this.caseEdgeMaterial = new THREE.MeshPhysicalMaterial({
            color: 0xe8e5e3,
            roughness: 0.32,
            metalness: 0.02,
            clearcoat: 0.55,
            clearcoatRoughness: 0.18
        });

        const caseGroup = new THREE.Group();
        caseGroup.name = "Custom_3D_Case_Group";
        caseGroup.userData.backOffsetZ = 0;
        caseGroup.userData.phoneSlug = slug;

        const rimMesh = new THREE.Mesh(rimGeo, this.caseEdgeMaterial);
        rimMesh.position.set(bodyCenterX, bodyCenterY, 0);
        caseGroup.add(rimMesh);

        const backMesh = new THREE.Mesh(caseBackGeo, this.caseMaterial);
        backMesh.position.set(bodyCenterX, bodyCenterY, zBackInner + backThickness / 2);
        caseGroup.add(backMesh);

        // 4. Gờ bảo vệ cụm camera nhô cao (Raised Camera Bezel Protection Ring)
        const lipBorder = 0.0008;
        const lipOuterW = holeW + 2 * lipBorder;
        const lipOuterH = holeH + 2 * lipBorder;
        const lipOuterR = Math.min(holeR + lipBorder, lipOuterW * 0.44);
        const lipHeight = 0.0008;

        const lipShape = this.createRoundedRectShape(lipOuterW, lipOuterH, lipOuterR);
        lipShape.holes.push(this.createRoundedRectPath(
            -holeW / 2,
            -holeH / 2,
            holeW,
            holeH,
            holeR
        ));
        const lipGeo = new THREE.ExtrudeGeometry(lipShape, {
            depth: lipHeight,
            bevelEnabled: true,
            bevelSegments: 2,
            bevelSize: 0.00018,
            bevelThickness: 0.00018
        });
        lipGeo.center();

        const lipMesh = new THREE.Mesh(lipGeo, this.caseEdgeMaterial);
        lipMesh.position.set(
            cam.x,
            cam.y,
            zBackOuter + lipHeight / 2
        );
        caseGroup.add(lipMesh);

        caseGroup.rotation.set(0, 0, 0);
        caseGroup.position.set(0, 0, 0);

        // Chạy thuật toán ROCA IRLS Weighted Procrustes kiểm chứng & căn chỉnh khít lên thân máy
        if (this.phoneMesh) {
            this.phoneGroup.updateMatrixWorld(true);
            const worldToPhone = this.phoneGroup.matrixWorld.clone().invert();
            const phoneInfo = this.getBodyBoundsInSpace(this.phoneMesh, worldToPhone);
            const caseInfo = this.getBodyBoundsInSpace(caseGroup, new THREE.Matrix4());
            if (phoneInfo && caseInfo) {
                const { qPoints, pPoints, weights } = this.buildCasePhoneRocaCorrespondences(
                    caseInfo,
                    phoneInfo,
                    cam,
                    0.00115
                );
                const rocaRes = this.solveRocaIrlsWeightedProcrustes3D(
                    qPoints,
                    pPoints,
                    weights,
                    new THREE.Vector3(1, 1, 1),
                    3
                );
                rocaRes.matrix.decompose(caseGroup.position, caseGroup.quaternion, caseGroup.scale);
                caseGroup.userData.rocaAlignment = rocaRes;
                this.lastRocaAlignment = { ...rocaRes, source: 'SmartTemplate3D_ROCA_IRLS', phoneSlug: slug };
            }
        }

        this.caseMesh = caseGroup;
        this.caseRimMesh = rimMesh;
        this.caseLipMesh = lipMesh;
        this.phoneGroup.add(this.caseMesh);
    }

    getLastRocaAlignment() {
        return this.lastRocaAlignment || null;
    }

    buildCasePhoneRocaCorrespondences(caseInfo, phoneInfo, cameraPlateau = null, backOffset = 0.0014) {
        const pBW = Math.max(0.04, phoneInfo.bodyWidth || phoneInfo.size.x);
        const cBW = Math.max(0.04, caseInfo.bodyWidth || caseInfo.size.x);
        const pBH = Math.max(0.08, phoneInfo.size.y);
        const cBH = Math.max(0.08, caseInfo.size.y);

        const wallAllowX = Math.max(0.0022, cBW - pBW);
        const targetCW = pBW + Math.min(0.0060, wallAllowX);
        const wallAllowY = Math.max(0.0022, cBH - pBH);
        const targetCH = pBH + Math.min(0.0060, wallAllowY);

        const pDepth = Math.max(0.005, phoneInfo.bodyMaxZ - phoneInfo.bodyMinZ);
        const cDepth = Math.max(0.005, caseInfo.bodyMaxZ - caseInfo.bodyMinZ);

        const sx = targetCW / cBW;
        const sy = targetCH / cBH;
        const sz = Math.max(0.92, (pDepth + 0.0024) / cDepth);
        const scale = new THREE.Vector3(sx, sy, sz);

        const cCX = caseInfo.bodyCenterX ?? caseInfo.center.x;
        const cCY = caseInfo.center.y;
        const pCX = phoneInfo.bodyCenterX ?? phoneInfo.center.x;
        const pCY = phoneInfo.center.y;

        const cMinZ = caseInfo.bodyMinZ;
        const cMaxZ = caseInfo.bodyMaxZ;
        const targetBackZ = phoneInfo.bodyMaxZ + backOffset;
        const cZMid = 0.5 * (cMinZ + cMaxZ);
        const pZMid = targetBackZ - (cMaxZ - cZMid) * sz;
        const pZFront = targetBackZ - (cMaxZ - cMinZ) * sz;

        const cHW = 0.5 * cBW, pHW = 0.5 * targetCW;
        const cHH = 0.5 * cBH, pHH = 0.5 * targetCH;

        const pairs = [
            // Mặt lưng +Z
            [[cCX, cCY - 0.12 * cBH, cMaxZ], [pCX, pCY - 0.12 * targetCH, targetBackZ], 0.92],
            [[cCX - 0.30 * cBW, cCY - 0.25 * cBH, cMaxZ], [pCX - 0.30 * targetCW, pCY - 0.25 * targetCH, targetBackZ], 0.90],
            [[cCX + 0.30 * cBW, cCY - 0.25 * cBH, cMaxZ], [pCX + 0.30 * targetCW, pCY - 0.25 * targetCH, targetBackZ], 0.90],
            [[cCX + 0.28 * cBW, cCY + 0.25 * cBH, cMaxZ], [pCX + 0.28 * targetCW, pCY + 0.25 * targetCH, targetBackZ], 0.88],
            // Viền hai hông vùng nửa dưới thuần khung (-X / +X)
            [[cCX - cHW, cCY - 0.20 * cBH, cZMid], [pCX - pHW, pCY - 0.20 * targetCH, pZMid], 0.92],
            [[cCX + cHW, cCY - 0.20 * cBH, cZMid], [pCX + pHW, pCY - 0.20 * targetCH, pZMid], 0.92],
            [[cCX - cHW, cCY - 0.34 * cBH, cMinZ], [pCX - pHW, pCY - 0.34 * targetCH, pZFront], 0.86],
            [[cCX + cHW, cCY - 0.34 * cBH, cMinZ], [pCX + pHW, pCY - 0.34 * targetCH, pZFront], 0.86],
            // Đỉnh và đáy khung (+Y / -Y)
            [[cCX, cCY + cHH, cZMid], [pCX, pCY + pHH, pZMid], 0.88],
            [[cCX, cCY - cHH, cZMid], [pCX, pCY - pHH, pZMid], 0.88],
            // Mép trước (-Z) giúp ma trận hiệp phương sai 3D đủ hạng 3 trục
            [[cCX - 0.32 * cBW, cCY + 0.36 * cBH, cMinZ], [pCX - 0.32 * targetCW, pCY + 0.36 * targetCH, pZFront], 0.84],
            [[cCX + 0.32 * cBW, cCY - 0.38 * cBH, cMinZ], [pCX + 0.32 * targetCW, pCY - 0.38 * targetCH, pZFront], 0.84]
        ];

        if (cameraPlateau) {
            const camX = Number(cameraPlateau.x || 0);
            const camY = Number(cameraPlateau.y || 0);
            const caseCamX = (camX - pCX) / sx + cCX;
            const caseCamY = (camY - pCY) / sy + cCY;
            pairs.push([[caseCamX, caseCamY, cMaxZ], [camX, camY, targetBackZ], 0.96]);
        }

        return {
            qPoints: pairs.map(r => new THREE.Vector3(r[0][0], r[0][1], r[0][2])),
            pPoints: pairs.map(r => new THREE.Vector3(r[1][0], r[1][1], r[1][2])),
            weights: pairs.map(r => r[2]),
            scale
        };
    }

    solveRocaIrlsWeightedProcrustes3D(qPoints, pPoints, baseWeights, scaleVec, numIters = 3) {
        const n = qPoints.length;
        const scaledQ = qPoints.map(q => new THREE.Vector3(q.x * scaleVec.x, q.y * scaleVec.y, q.z * scaleVec.z));
        let curWeights = baseWeights.map(w => Math.max(0, w));

        let finalQuat = new THREE.Quaternion();
        let finalTrans = new THREE.Vector3();
        let weightedError = 0;

        for (let iter = 0; iter < Math.max(1, numIters); iter++) {
            let wSum = 0;
            for (let i = 0; i < n; i++) wSum += curWeights[i];
            wSum = Math.max(wSum, 1e-12);
            const wNorm = curWeights.map(w => w / wSum);

            const muQ = new THREE.Vector3();
            const muP = new THREE.Vector3();
            for (let i = 0; i < n; i++) {
                muQ.addScaledVector(scaledQ[i], wNorm[i]);
                muP.addScaledVector(pPoints[i], wNorm[i]);
            }

            // Ma trận hiệp phương sai S = sum w_i * (x_i * y_i^T) cho Horn 4x4 quaternion eigensolver (tương đương SVD SO(3))
            let Sxx = 0, Sxy = 0, Sxz = 0;
            let Syx = 0, Syy = 0, Syz = 0;
            let Szx = 0, Szy = 0, Szz = 0;
            for (let i = 0; i < n; i++) {
                const wi = wNorm[i];
                const x = scaledQ[i].x - muQ.x, y = scaledQ[i].y - muQ.y, z = scaledQ[i].z - muQ.z;
                const px = pPoints[i].x - muP.x, py = pPoints[i].y - muP.y, pz = pPoints[i].z - muP.z;
                Sxx += wi * x * px; Sxy += wi * x * py; Sxz += wi * x * pz;
                Syx += wi * y * px; Syy += wi * y * py; Syz += wi * y * pz;
                Szx += wi * z * px; Szy += wi * z * py; Szz += wi * z * pz;
            }

            // Ma trận đối xứng 4x4 Davenport K (chỉ mục 0=w, 1=x, 2=y, 3=z)
            const K = [
                [Sxx + Syy + Szz, Syz - Szy, Szx - Sxz, Sxy - Syx],
                [Syz - Szy, Sxx - Syy - Szz, Sxy + Syx, Szx + Sxz],
                [Szx - Sxz, Sxy + Syx, -Sxx + Syy - Szz, Syz + Szy],
                [Sxy - Syx, Szx + Sxz, Syz + Szy, -Sxx - Syy + Szz]
            ];
            const V = [
                [1, 0, 0, 0],
                [0, 1, 0, 0],
                [0, 0, 1, 0],
                [0, 0, 0, 1]
            ];

            // Jacobi rotations trên ma trận đối xứng 4x4 -> vector riêng ứng với giá trị riêng lớn nhất
            for (let sweep = 0; sweep < 25; sweep++) {
                let p = 0, q = 1, maxOff = 0;
                for (let r = 0; r < 4; r++) {
                    for (let c = r + 1; c < 4; c++) {
                        const val = Math.abs(K[r][c]);
                        if (val > maxOff) {
                            maxOff = val;
                            p = r;
                            q = c;
                        }
                    }
                }
                if (maxOff < 1e-14) break;
                const app = K[p][p], aqq = K[q][q], apq = K[p][q];
                const tau = (aqq - app) / (2 * apq);
                const t = tau >= 0 ? 1 / (tau + Math.sqrt(1 + tau * tau)) : -1 / (-tau + Math.sqrt(1 + tau * tau));
                const c = 1 / Math.sqrt(1 + t * t);
                const s = t * c;

                K[p][p] = app - t * apq;
                K[q][q] = aqq + t * apq;
                K[p][q] = 0;
                K[q][p] = 0;
                for (let r = 0; r < 4; r++) {
                    if (r !== p && r !== q) {
                        const krp = K[r][p], krq = K[r][q];
                        K[r][p] = c * krp - s * krq;
                        K[p][r] = K[r][p];
                        K[r][q] = s * krp + c * krq;
                        K[q][r] = K[r][q];
                    }
                    const vrp = V[r][p], vrq = V[r][q];
                    V[r][p] = c * vrp - s * vrq;
                    V[r][q] = s * vrp + c * vrq;
                }
            }

            let bestCol = 0;
            for (let c = 1; c < 4; c++) {
                if (K[c][c] > K[bestCol][bestCol]) bestCol = c;
            }
            const quat = new THREE.Quaternion(V[1][bestCol], V[2][bestCol], V[3][bestCol], V[0][bestCol]).normalize();
            const rotMuQ = muQ.clone().applyQuaternion(quat);
            const trans = muP.clone().sub(rotMuQ);

            finalQuat = quat;
            finalTrans = trans;

            // Tính phần dư và cập nhật trọng số IRLS theo ROCA (alignment_ops.irls)
            weightedError = 0;
            const nextWeights = new Array(n);
            for (let i = 0; i < n; i++) {
                const pred = scaledQ[i].clone().applyQuaternion(quat).add(trans);
                const err = pred.distanceTo(pPoints[i]);
                weightedError += wNorm[i] * err;
                nextWeights[i] = Math.max(0, baseWeights[i]) / Math.max(err, 1e-5);
            }
            curWeights = nextWeights;
        }

        const matrix = new THREE.Matrix4().compose(finalTrans, finalQuat, scaleVec);
        return {
            algorithm: 'ROCA_IRLS_WeightedProcrustes',
            iterations: numIters,
            correspondenceCount: n,
            weightedError: Number(weightedError.toFixed(8)),
            scale: [scaleVec.x, scaleVec.y, scaleVec.z],
            quaternion: [finalQuat.x, finalQuat.y, finalQuat.z, finalQuat.w],
            translation: [finalTrans.x, finalTrans.y, finalTrans.z],
            matrix,
            matrixElements: Array.from(matrix.elements)
        };
    }

    getDefaultCaseModelUrl(phoneSlug = this.options.phoneSlug) {
        // Không còn dùng s.fbx (iPhone 14 Pro cố định) gây lệch nút bấm & lỗ loa trên các dòng iPhone khác;
        // luôn dựng vỏ ốp TPU/MagSafe hoặc Smart Template 3D chuẩn kích thước, bo góc, nút bấm & cổng sạc theo từng máy.
        return '';
    }

    getPhoneModelBoundsInPhoneSpace() {
        if (!this.phoneMesh) return null;

        this.phoneGroup.updateMatrixWorld(true);
        this.phoneMesh.updateMatrixWorld(true);
        const worldToPhone = this.phoneGroup.matrixWorld.clone().invert();
        const bounds = new THREE.Box3();
        const point = new THREE.Vector3();

        this.phoneMesh.traverse(object => {
            if (!object.isMesh || !object.geometry.attributes.position) return;
            const positions = object.geometry.attributes.position;
            const objectToPhone = worldToPhone.clone().multiply(object.matrixWorld);
            for (let i = 0; i < positions.count; i++) {
                point.fromBufferAttribute(positions, i).applyMatrix4(objectToPhone);
                bounds.expandByPoint(point);
            }
        });

        return bounds.isEmpty() ? null : bounds;
    }

    getBodyBoundsInSpace(rootObject, spaceMatrixInv) {
        if (!rootObject) return null;
        rootObject.updateMatrixWorld(true);
        const fullBounds = new THREE.Box3();
        const midBandBounds = new THREE.Box3();
        const lowerBounds = new THREE.Box3();
        const point = new THREE.Vector3();

        rootObject.traverse(object => {
            if (!object.isMesh || !object.geometry.attributes.position) return;
            const positions = object.geometry.attributes.position;
            const toSpace = spaceMatrixInv.clone().multiply(object.matrixWorld);
            for (let i = 0; i < positions.count; i++) {
                point.fromBufferAttribute(positions, i).applyMatrix4(toSpace);
                fullBounds.expandByPoint(point);
            }
        });
        if (fullBounds.isEmpty()) return null;

        const fullCenterY = (fullBounds.min.y + fullBounds.max.y) / 2;
        rootObject.traverse(object => {
            if (!object.isMesh || !object.geometry.attributes.position) return;
            const positions = object.geometry.attributes.position;
            const toSpace = spaceMatrixInv.clone().multiply(object.matrixWorld);
            for (let i = 0; i < positions.count; i++) {
                point.fromBufferAttribute(positions, i).applyMatrix4(toSpace);
                if (point.y < fullCenterY - 0.005) {
                    lowerBounds.expandByPoint(point);
                }
                // Vùng nửa dưới thuần khung (-45mm..-8mm): không dính nút bấm, cụm camera hay gờ góc Armor
                if (point.y <= fullCenterY - 0.008 && point.y >= fullCenterY - 0.045) {
                    midBandBounds.expandByPoint(point);
                }
            }
        });

        const zRef = lowerBounds.isEmpty() ? fullBounds : lowerBounds;
        const wRef = midBandBounds.isEmpty() ? zRef : midBandBounds;
        return {
            fullBounds,
            bodyMinZ: zRef.min.z,
            bodyMaxZ: zRef.max.z,
            bodyWidth: wRef.max.x - wRef.min.x,
            bodyCenterX: (wRef.min.x + wRef.max.x) / 2,
            center: fullBounds.getCenter(new THREE.Vector3()),
            size: fullBounds.getSize(new THREE.Vector3())
        };
    }

    async loadCaseModel(modelUrl) {
        if (modelUrl === this.caseModelUrl || modelUrl === this.caseModelRequestUrl) return;
        const requestId = ++this.caseModelRequestId;
        this.caseModelRequestUrl = modelUrl;
        try {
            const lowerUrl = modelUrl.toLowerCase();
            const cleanUrl = modelUrl.split(/[?#]/, 1)[0].toLowerCase();
            const isFbx = cleanUrl.endsWith('.fbx');
            const isRocaGlb = !isFbx && (lowerUrl.includes('/roca_') || cleanUrl.endsWith('.glb'));
            const flipFbxDepth = lowerUrl.includes('/iphone-14-magsafe/s.fbx');
            const fetchUrl = isRocaGlb
                ? `${modelUrl}${modelUrl.includes('?') ? '&' : '?'}t=${Date.now()}`
                : modelUrl;
            const model = isFbx
                ? await this.fbxLoader.loadAsync(fetchUrl)
                : (await this.gltfLoader.loadAsync(fetchUrl)).scene;
            if (requestId !== this.caseModelRequestId) return;
            const flipFbxWidth = lowerUrl.includes('/iphone-14-magsafe/s.fbx');
            const dims = this.phoneDimensions;
            const phoneBounds = isFbx ? this.getPhoneModelBoundsInPhoneSpace() : null;
            const phoneSize = phoneBounds?.getSize(new THREE.Vector3());
            if (isFbx && (!phoneSize || phoneSize.x <= 0 || phoneSize.y <= 0)) {
                throw new Error(`Không đo được kích thước điện thoại để lắp ốp "${modelUrl}".`);
            }
            model.updateMatrixWorld(true);
            const sourceBounds = new THREE.Box3().setFromObject(model);
            const sourceSize = sourceBounds.getSize(new THREE.Vector3());
            if (sourceSize.x <= 0 || sourceSize.y <= 0 || sourceSize.z <= 0) {
                throw new Error(`Mô hình ốp "${modelUrl}" không có kích thước hợp lệ.`);
            }

            if (isRocaGlb) {
                // Căn chỉnh & gắn ốp vào thân máy bằng thuật toán ROCA IRLS Weighted Procrustes (SVD/Quaternion SO(3))
                this.phoneGroup.updateMatrixWorld(true);
                const worldToPhone = this.phoneGroup.matrixWorld.clone().invert();
                const phoneInfo = this.getBodyBoundsInSpace(this.phoneMesh, worldToPhone);
                const caseInfo = this.getBodyBoundsInSpace(model, new THREE.Matrix4());

                if (phoneInfo && caseInfo) {
                    const { qPoints, pPoints, weights, scale } = this.buildCasePhoneRocaCorrespondences(
                        caseInfo,
                        phoneInfo,
                        this.cameraPlateauInfo,
                        0.0014
                    );
                    const rocaMount = this.solveRocaIrlsWeightedProcrustes3D(qPoints, pPoints, weights, scale, 3);
                    rocaMount.matrix.decompose(model.position, model.quaternion, model.scale);
                    model.updateMatrixWorld(true);
                    model.userData.rocaAlignment = rocaMount;
                    this.lastRocaAlignment = {
                        ...rocaMount,
                        source: 'ROCA_GLB_IRLS_WeightedProcrustes',
                        phoneSlug: this.options.phoneSlug,
                        modelUrl
                    };
                } else {
                    model.scale.set(1, 1, 1);
                    model.updateMatrixWorld(true);
                    const center = new THREE.Box3().setFromObject(model).getCenter(new THREE.Vector3());
                    model.position.set(-center.x, -center.y, 0.0025);
                }
            } else {
                const targetSize = isFbx
                    ? new THREE.Vector3(
                        phoneSize.x + 0.0010,
                        phoneSize.y + 0.0010,
                        dims.depth + 0.002
                    )
                    : new THREE.Vector3(dims.width, dims.height, dims.depth);

                model.scale.set(
                    (targetSize.x / sourceSize.x) * (flipFbxWidth ? -1 : 1),
                    targetSize.y / sourceSize.y,
                    (targetSize.z / sourceSize.z) * (flipFbxDepth ? -1 : 1)
                );
                model.updateMatrixWorld(true);
                const scaledBounds = new THREE.Box3().setFromObject(model);
                model.position.sub(scaledBounds.getCenter(new THREE.Vector3()));
                if (isFbx) {
                    this.fitFbxCameraOpening(model, targetSize, flipFbxWidth);
                }
            }

            const fittedCase = new THREE.Group();
            fittedCase.name = 'Phone_Case_Model';
            fittedCase.position.set(0, 0, 0);
            fittedCase.userData.backOffsetZ = isFbx ? 0.0012 : 0;
            fittedCase.position.z = fittedCase.userData.backOffsetZ;
            fittedCase.add(model);
            fittedCase.traverse(object => {
                if (!object.isMesh) return;
                if (isFbx) {
                    const sourceMaterials = Array.isArray(object.material)
                        ? object.material
                        : [object.material];
                    const caseMaterials = sourceMaterials.map(sourceMaterial => {
                        const material = sourceMaterial.clone();
                        const sourceColor = material.color || new THREE.Color(0xffffff);
                        const luminance = sourceColor.r * 0.2126
                            + sourceColor.g * 0.7152
                            + sourceColor.b * 0.0722;
                        if (luminance < 0.2) {
                            material.userData.caseShell = true;
                            material.color.set(this.caseTintColor);
                        }
                        return material;
                    });
                    object.material = Array.isArray(object.material)
                        ? caseMaterials
                        : caseMaterials[0];
                }
                object.castShadow = true;
                object.receiveShadow = true;
            });

            if (this.caseMesh) {
                this.phoneGroup.remove(this.caseMesh);
                this.caseMesh.traverse(object => {
                    if (object.geometry) object.geometry.dispose();
                });
            }
            this.caseMesh = fittedCase;
            this.caseRimMesh = null;
            this.caseLipMesh = null;
            this.caseModelUrl = modelUrl;
            this.phoneGroup.add(this.caseMesh);
            this.applyCaseModelAppearance();
        } catch (error) {
            if (requestId === this.caseModelRequestId) {
                console.error(`Không tải được mô hình ốp "${modelUrl}".`, error);
            }
        } finally {
            if (requestId === this.caseModelRequestId) {
                this.caseModelRequestUrl = null;
            }
        }
    }

    fitFbxCameraOpening(model, targetSize, flipWidth) {
        const camera = this.cameraPlateauInfo;
        if (!camera) return;

        model.updateMatrixWorld(true);
        // Tọa độ chuẩn hóa của lỗ khoét camera trong s.fbx (gốc ở +X, bị đảo sang -X khi flipWidth = true)
        const sourceCenterX = (flipWidth ? -0.1649 : 0.1649) * targetSize.x;
        const sourceCenterY = 0.3303 * targetSize.y;
        const sourceOpeningWidth = 0.494 * targetSize.x;
        const sourceOpeningHeight = 0.256 * targetSize.y;
        const openingScaleX = (camera.width + 0.0012) / sourceOpeningWidth;
        const openingScaleY = (camera.height + 0.0012) / sourceOpeningHeight;
        const rimLimitX = targetSize.x / 2 - 0.0022;
        const rimLimitY = targetSize.y / 2 - 0.0022;
        const magSafeBounds = new THREE.Box3();

        model.traverse(object => {
            if (!object.isMesh || object.name.startsWith('14_pro_magsafe_case')) return;
            magSafeBounds.expandByObject(object);
        });
        if (!magSafeBounds.isEmpty()) {
            magSafeBounds.expandByScalar(0.002);
        }

        model.traverse(object => {
            if (!object.isMesh || !object.name.startsWith('14_pro_magsafe_case')) return;

            const positions = object.geometry.attributes.position;
            const toCaseSpace = object.matrixWorld.clone();
            const fromCaseSpace = toCaseSpace.clone().invert();
            const point = new THREE.Vector3();
            let changed = false;

            for (let i = 0; i < positions.count; i++) {
                point.fromBufferAttribute(positions, i).applyMatrix4(toCaseSpace);
                if (magSafeBounds.containsPoint(point)) continue;
                if (Math.abs(point.x) > rimLimitX || Math.abs(point.y) > rimLimitY) continue;

                const normalizedX = (point.x - sourceCenterX) / (sourceOpeningWidth / 2);
                const normalizedY = (point.y - sourceCenterY) / (sourceOpeningHeight / 2);
                const edgeDistance = Math.max(Math.abs(normalizedX), Math.abs(normalizedY));
                if (edgeDistance > 1.22) continue;

                const weight = 1 - THREE.MathUtils.smoothstep(edgeDistance, 1.08, 1.22);
                point.x += (camera.x + (point.x - sourceCenterX) * openingScaleX - point.x) * weight;
                point.y += (camera.y + (point.y - sourceCenterY) * openingScaleY - point.y) * weight;
                point.applyMatrix4(fromCaseSpace);
                positions.setXYZ(i, point.x, point.y, point.z);
                changed = true;
            }

            if (changed) {
                positions.needsUpdate = true;
                object.geometry.computeVertexNormals();
                object.geometry.computeBoundingBox();
                object.geometry.computeBoundingSphere();
            }
        });
    }

    setCaseAppearance(color, opacity) {
        if (/^#[0-9a-f]{6}$/i.test(color)) {
            this.caseTintColor = color;
        }
        if (Number.isFinite(opacity)) {
            this.caseOpacity = THREE.MathUtils.clamp(opacity, 0.15, 0.85);
        }
        this.applyCaseModelAppearance();
    }

    applyCaseModelAppearance() {
        if (!this.caseModelUrl?.toLowerCase().endsWith('.fbx') || !this.caseMesh) return;

        this.caseMesh.traverse(object => {
            if (!object.isMesh) return;
            const materials = Array.isArray(object.material)
                ? object.material
                : [object.material];
            materials.forEach(material => {
                if (!material.userData.caseShell) return;
                material.color.set(this.caseTintColor);
                material.transparent = true;
                material.opacity = this.caseOpacity;
                material.depthWrite = false;
                material.roughness = 0.22;
                material.metalness = 0.02;
                material.needsUpdate = true;
            });
        });
    }

    // ==================================================================================
    // CÁC KIỂU DÁNG ỐP LƯNG CHUYÊN NGHIỆP (0ms DELAY)
    // ==================================================================================
    setCaseStyle(caseCode, productOptions = null) {
        this.currentCaseStyle = caseCode || 'OL01';
        this.currentCaseOptions = productOptions;
        if (!this.caseMaterial) return;

        // Sản phẩm ốp trong DB: chỉ dùng s.fbx khi là ốp trong suốt (Clear) không có model 3D riêng;
        // còn ốp Da / Carbon / Silicone màu / ảnh hoa văn Admin tải lên dùng vỏ ôm sát + texture thật để hiển thị đúng chất liệu.
        const matLower = String(productOptions?.materialType || '').toLowerCase();
        const texLower = String(productOptions?.textureUrl || '').toLowerCase();
        const isClearMagSafe = matLower.includes('clear') || matLower.includes('trong') || (!texLower && caseCode === 'OL01');
        let modelUrl = productOptions?.modelUrl || (isClearMagSafe ? this.getDefaultCaseModelUrl() : '');
        // Chỉ tải model 3D GLB nếu tương thích với dòng máy đang hiển thị
        if (modelUrl) {
            const lowerModelUrl = modelUrl.toLowerCase();
            const isRocaBuilt = lowerModelUrl.includes('/roca_');
            const isCaseForIPhoneX = lowerModelUrl.includes('iphone-x');
            const isCurrentIPhoneX = (this.options.phoneSlug === 'iphone-x');
            if (lowerModelUrl.includes('/roca_products/')) {
                // Use the fitted phone shell and uploaded photo instead of a generic reconstructed mesh.
                modelUrl = '';
            }
            if (!isRocaBuilt && isCaseForIPhoneX && !isCurrentIPhoneX) {
                // Tuyệt đối không dùng ốp GLB của iPhone X cho iPhone 15/16/11 để tránh lệch camera
                modelUrl = '';
            }
        }

        if (modelUrl) {
            if (modelUrl !== this.caseModelUrl) {
                this.caseModelLoadPromise = this.loadCaseModel(modelUrl);
            } else {
                this.caseModelLoadPromise = Promise.resolve();
            }
            if (modelUrl.toLowerCase().includes('/roca_') || modelUrl.toLowerCase().endsWith('.glb')) {
                return;
            }
        } else {
            if (!this.caseMesh || this.caseModelUrl || this.caseMesh.userData?.phoneSlug !== this.options.phoneSlug) {
                this.buildFitted3DCase();
            }
            this.caseModelLoadPromise = Promise.resolve();
        }

        const ctx = this.caseCtx;
        const cvs = this.caseCanvas;
        ctx.clearRect(0, 0, cvs.width, cvs.height);

        // Sản phẩm do Admin nhập: dùng ảnh thật làm texture trên mặt lưng ốp 3D.
        // Hình dáng ốp vẫn được dựng tự động theo kích thước điện thoại đang tải.
        if (productOptions && productOptions.textureUrl) {
            const material = String(productOptions.materialType || 'Silicone').toLowerCase();
            const isClear = material.includes('clear') || material.includes('trong');
            const isLeather = material.includes('leather') || material.includes('da');
            const isCarbon = material.includes('carbon');
            const isHard = material.includes('hard') || material.includes('armor') || material.includes('shockproof');
            // Fill base material tint immediately so canvas is never empty black while texture loads
            ctx.fillStyle = isLeather ? '#7a5233' : (isCarbon || isHard ? '#26282e' : (isClear ? '#dde5f0' : '#3b4a5e'));
            ctx.fillRect(0, 0, cvs.width, cvs.height);
            this.caseTexture.needsUpdate = true;
            this.caseMaterial.color.set(0xffffff);
            this.caseMaterial.transparent = isClear;
            this.caseMaterial.opacity = isClear ? 0.72 : 1.0;
            this.caseMaterial.transmission = isClear ? 0.45 : 0.0;
            this.caseMaterial.roughness = isLeather ? 0.82 : (isCarbon ? 0.34 : (isHard ? 0.28 : (isClear ? 0.08 : 0.72)));
            this.caseMaterial.metalness = isCarbon ? 0.32 : (isHard ? 0.14 : 0.02);
            this.caseMaterial.clearcoat = isClear ? 0.95 : (isCarbon ? 0.65 : (isHard ? 0.75 : (isLeather ? 0.20 : 0.18)));
            this.caseEdgeMaterial.color.set(
                isLeather ? 0x6b4b32 : (isCarbon || isHard ? 0x24262b : (material.includes('pink') || material.includes('hồng') ? 0xe9b8c5 : 0xe8e5e3))
            );
            this.caseEdgeMaterial.transparent = isClear;
            this.caseEdgeMaterial.opacity = isClear ? 0.62 : 1.0;
            this.caseEdgeMaterial.transmission = isClear ? 0.45 : 0.0;
            this.caseEdgeMaterial.roughness = isLeather ? 0.75 : (isCarbon ? 0.32 : 0.42);
            this.caseEdgeMaterial.needsUpdate = true;

            const image = new Image();
            image.onload = () => {
                // Preserve the full uploaded composition; extend edge pixels rather than cropping its design.
                const scale = Math.min(cvs.width / image.width, cvs.height / image.height);
                const drawWidth = image.width * scale;
                const drawHeight = image.height * scale;
                const offsetX = (cvs.width - drawWidth) / 2;
                const offsetY = (cvs.height - drawHeight) / 2;
                ctx.clearRect(0, 0, cvs.width, cvs.height);
                ctx.drawImage(image, offsetX, offsetY, drawWidth, drawHeight);
                if (offsetX > 0) {
                    ctx.drawImage(image, 0, 0, 1, image.height, 0, offsetY, offsetX, drawHeight);
                    ctx.drawImage(image, image.width - 1, 0, 1, image.height, offsetX + drawWidth, offsetY, offsetX, drawHeight);
                }
                if (offsetY > 0) {
                    ctx.drawImage(image, 0, 0, image.width, 1, offsetX, 0, drawWidth, offsetY);
                    ctx.drawImage(image, 0, image.height - 1, image.width, 1, offsetX, offsetY + drawHeight, drawWidth, offsetY);
                }
                this.caseTexture.needsUpdate = true;
            };
            image.onerror = () => console.warn('Không tải được ảnh texture ốp:', productOptions.textureUrl);
            image.src = productOptions.textureUrl;
            this.caseTexture.needsUpdate = true;
            this.caseMaterial.map = this.caseTexture;
            this.caseMaterial.needsUpdate = true;
            return;
        }

        this.caseMaterial.map = this.caseTexture;

        // OL01: ỐP TRONG SUỐT MAGSAFE (CLEAR MAGSAFE CASE)
        if (caseCode === 'OL01' || caseCode.includes('Trong Suốt') || caseCode.includes('MagSafe')) {
            this.caseMaterial.color.set(0xffffff);
            this.caseMaterial.transparent = true;
            this.caseMaterial.opacity = 0.65;
            this.caseMaterial.transmission = 0.88;
            this.caseMaterial.roughness = 0.06;
            this.caseMaterial.metalness = 0.02;
            this.caseMaterial.clearcoat = 1.0;

            // Vẽ vòng nam châm MagSafe màu trắng chuẩn xác
            this.drawMagSafeRing(ctx, cvs.width, cvs.height);
        }
        // OL02: ỐP DA BÒ THUỘC TITAN GOLD (LUXURY LEATHER CASE)
        else if (caseCode === 'OL02' || caseCode.includes('Da')) {
            this.caseMaterial.color.set(0xb38654); // Da bò màu Caramel / Titan Gold
            this.caseMaterial.transparent = false;
            this.caseMaterial.opacity = 1.0;
            this.caseMaterial.transmission = 0.0;
            this.caseMaterial.roughness = 0.78;
            this.caseMaterial.metalness = 0.06;
            this.caseMaterial.clearcoat = 0.25;

            // Vẽ vân da và đường chỉ may thủ công (Saddle Stitching)
            this.drawLeatherPattern(ctx, cvs.width, cvs.height);
        }
        // OL03: ỐP SỢI CARBON SPORT (CARBON FIBER CASE)
        else if (caseCode === 'OL03' || caseCode.includes('Carbon')) {
            this.caseMaterial.color.set(0x222225); // Đen sợi carbon
            this.caseMaterial.transparent = false;
            this.caseMaterial.opacity = 1.0;
            this.caseMaterial.transmission = 0.0;
            this.caseMaterial.roughness = 0.38;
            this.caseMaterial.metalness = 0.32;
            this.caseMaterial.clearcoat = 0.55;

            // Vẽ họa tiết sợi dệt carbon đa giác
            this.drawCarbonFiberPattern(ctx, cvs.width, cvs.height);
        }
        // OL04: ỐP LIQUID SILICONE CAO CẤP (SILICONE CASE)
        else {
            this.caseMaterial.color.set(0x3a4252); // Xanh Navy Titan sang trọng
            this.caseMaterial.transparent = false;
            this.caseMaterial.opacity = 1.0;
            this.caseMaterial.transmission = 0.0;
            this.caseMaterial.roughness = 0.88;
            this.caseMaterial.metalness = 0.02;
            this.caseMaterial.clearcoat = 0.05;

            this.drawSiliconeFinish(ctx, cvs.width, cvs.height);
        }

        this.caseTexture.needsUpdate = true;
        this.caseMaterial.needsUpdate = true;
    }

    // Vẽ vòng nam châm MagSafe chuẩn xác ở giữa lưng máy
    drawMagSafeRing(ctx, w, h) {
        ctx.save();
        const centerX = w / 2;
        const centerY = h / 2 + 80;
        const ringRadius = 260;

        // Vòng tròn MagSafe chính
        ctx.lineWidth = 26;
        ctx.strokeStyle = "rgba(255, 255, 255, 0.88)";
        ctx.shadowColor = "rgba(0, 0, 0, 0.25)";
        ctx.shadowBlur = 10;
        ctx.beginPath();
        ctx.arc(centerX, centerY, ringRadius, 0, Math.PI * 2);
        ctx.stroke();

        // Thanh căn chỉnh dọc ở dưới vòng tròn (Alignment Bar)
        ctx.fillStyle = "rgba(255, 255, 255, 0.88)";
        ctx.beginPath();
        ctx.roundRect(centerX - 13, centerY + ringRadius + 40, 26, 90, 12);
        ctx.fill();

        ctx.restore();
    }

    // Vẽ vân da và đường chỉ may thủ công (Leather Stitching)
    drawLeatherPattern(ctx, w, h) {
        ctx.save();
        ctx.fillStyle = "#8d643a";
        ctx.fillRect(0, 0, w, h);

        // Hạt vân da vi mô
        for (let i = 0; i < 4000; i++) {
            const rx = Math.random() * w;
            const ry = Math.random() * h;
            ctx.fillStyle = Math.random() > 0.5 ? "rgba(0,0,0,0.06)" : "rgba(255,255,255,0.04)";
            ctx.fillRect(rx, ry, 3, 3);
        }

        // Đường chỉ may viền đứt nét (Saddle Stitching)
        ctx.strokeStyle = "rgba(240, 220, 180, 0.85)";
        ctx.lineWidth = 6;
        ctx.setLineDash([18, 14]);
        ctx.strokeRect(50, 50, w - 100, h - 100);

        ctx.restore();
    }

    // Vẽ sợi dệt Carbon Kevlar đa chiều
    drawCarbonFiberPattern(ctx, w, h) {
        ctx.save();
        ctx.fillStyle = "#161618";
        ctx.fillRect(0, 0, w, h);

        const step = 20;
        for (let y = 0; y < h; y += step) {
            for (let x = 0; x < w; x += step) {
                const isEven = ((x / step) + (y / step)) % 2 === 0;
                ctx.fillStyle = isEven ? "rgba(45, 45, 52, 0.95)" : "rgba(18, 18, 20, 0.95)";
                ctx.fillRect(x, y, step, step);

                // Đường sợi vân chéo
                ctx.strokeStyle = isEven ? "rgba(70, 70, 80, 0.35)" : "rgba(0, 0, 0, 0.4)";
                ctx.lineWidth = 2;
                ctx.beginPath();
                ctx.moveTo(x, y);
                ctx.lineTo(x + step, y + step);
                ctx.stroke();
            }
        }
        ctx.restore();
    }

    // Hoàn thiện Liquid Silicone mịn màng
    drawSiliconeFinish(ctx, w, h) {
        ctx.save();
        ctx.fillStyle = "#2c3340";
        ctx.fillRect(0, 0, w, h);

        // Logo Apple chìm tinh tế
        ctx.translate(w / 2, h / 2 + 50);
        ctx.scale(0.8, 0.8);
        ctx.fillStyle = "rgba(0, 0, 0, 0.15)";
        ctx.beginPath();
        ctx.arc(-30, -15, 50, 0, Math.PI * 2);
        ctx.arc(30, -15, 50, 0, Math.PI * 2);
        ctx.arc(-25, 30, 55, 0, Math.PI * 2);
        ctx.arc(25, 30, 55, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
    }

    // Bật / tắt hiển thị ốp lưng (Xem máy trần nguyên bản giống y ảnh mẫu)
    toggleCaseVisibility() {
        this.isCaseVisible = !this.isCaseVisible;
        if (this.caseMesh) {
            this.caseMesh.visible = this.isCaseVisible;
        }
        return this.isCaseVisible;
    }

    // Tách ốp (Exploded / Disassembly View Animation)
    toggleExplodedView() {
        this.isExploded = !this.isExploded;
        this.targetCaseX = this.isExploded ? 0.066 : 0.0;
        return this.isExploded;
    }

    // Tải ảnh Snapshot chất lượng cao về máy
    downloadSnapshot(filename = 'iPhone15Pro_3DTryOn.jpg') {
        this.renderer.render(this.scene, this.camera);
        const dataUrl = this.renderer.domElement.toDataURL("image/jpeg", 0.95);
        const link = document.createElement('a');
        link.download = filename;
        link.href = dataUrl;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
    }

    // Reset góc nhìn 3/4, giữ trọn thiết bị phía trên dock.
    resetCameraView() {
        this.phoneGroup.position.set(0, 0, 0);
        this.phoneGroup.rotation.set(0.04, -0.32, 0);
        this.camera.position.set(0.057, -0.022, 0.42);
        this.controls.target.set(0, -0.03, 0);
        this.controls.update();
    }

    // Góc nhìn nhanh: mặt sau, mặt trước, cạnh trái, cạnh phải
    setCameraPresetView(preset) {
        this.phoneGroup.position.set(0, 0, 0);
        this.phoneGroup.rotation.set(0, 0, 0);
        const dist = 0.42;
        if (preset === 'front') {
            this.camera.position.set(0, -0.022, -dist);
        } else if (preset === 'left') {
            this.camera.position.set(-dist, -0.022, 0);
        } else if (preset === 'right') {
            this.camera.position.set(dist, -0.022, 0);
        } else {
            this.camera.position.set(0, -0.022, dist);
        }
        this.controls.target.set(0, -0.03, 0);
        this.controls.update();
    }

    // ==================================================================================
    // HELPERS HÌNH HỌC VÀ TEXTURE
    // ==================================================================================
    createRoundedRectShape(w, h, r) {
        const shape = new THREE.Shape();
        const x = -w / 2;
        const y = -h / 2;
        shape.moveTo(x + r, y);
        shape.lineTo(x + w - r, y);
        shape.quadraticCurveTo(x + w, y, x + w, y + r);
        shape.lineTo(x + w, y + h - r);
        shape.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
        shape.lineTo(x + r, y + h);
        shape.quadraticCurveTo(x, y + h, x, y + h - r);
        shape.lineTo(x, y + r);
        shape.quadraticCurveTo(x, y, x + r, y);
        return shape;
    }

    createRoundedRectPath(x, y, w, h, r) {
        const path = new THREE.Path();
        path.moveTo(x + r, y);
        path.lineTo(x + w - r, y);
        path.quadraticCurveTo(x + w, y, x + w, y + r);
        path.lineTo(x + w, y + h - r);
        path.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
        path.lineTo(x + r, y + h);
        path.quadraticCurveTo(x, y + h, x, y + h - r);
        path.lineTo(x, y + r);
        path.quadraticCurveTo(x, y, x + r, y);
        return path;
    }

    // Vẽ Logo Apple ánh kim sắc nét ở trung tâm mặt lưng
    generateAppleLogoTexture(baseColorHex) {
        const canvas = document.createElement('canvas');
        canvas.width = 1024;
        canvas.height = 2048;
        const ctx = canvas.getContext('2d');

        // Nền mặt lưng
        ctx.fillStyle = `#${baseColorHex.toString(16).padStart(6, '0')}`;
        ctx.fillRect(0, 0, canvas.width, canvas.height);

        // Logo Apple ánh kim ở giữa
        ctx.save();
        ctx.translate(512, 1024);
        ctx.scale(1.05, 1.05);

        ctx.fillStyle = "rgba(165, 150, 132, 0.42)";

        // Lá quả táo
        ctx.beginPath();
        ctx.ellipse(8, -130, 24, 40, Math.PI / 4, 0, Math.PI * 2);
        ctx.fill();

        // Thân quả táo
        ctx.beginPath();
        ctx.arc(-44, -20, 70, 0, Math.PI * 2);
        ctx.arc(44, -20, 70, 0, Math.PI * 2);
        ctx.arc(-36, 45, 78, 0, Math.PI * 2);
        ctx.arc(36, 45, 78, 0, Math.PI * 2);
        ctx.fill();

        // Vết cắn khuyết
        ctx.globalCompositeOperation = 'destination-out';
        ctx.beginPath();
        ctx.arc(92, -10, 50, 0, Math.PI * 2);
        ctx.fill();

        // Khuyết trên
        ctx.beginPath();
        ctx.arc(0, -92, 24, 0, Math.PI * 2);
        ctx.fill();

        ctx.restore();

        const tex = new THREE.CanvasTexture(canvas);
        tex.colorSpace = THREE.SRGBColorSpace;
        tex.flipY = false;
        tex.anisotropy = Math.min(this.renderer.capabilities.getMaxAnisotropy(), 8);
        return tex;
    }

    // Vẽ logo Redmi thanh lịch ở góc dưới bên trái mặt lưng
    generateRedmiLogoTexture(baseColorHex) {
        const canvas = document.createElement('canvas');
        canvas.width = 1024;
        canvas.height = 2048;
        const ctx = canvas.getContext('2d');

        // Nền mặt lưng gradient
        ctx.fillStyle = `#${baseColorHex.toString(16).padStart(6, '0')}`;
        ctx.fillRect(0, 0, canvas.width, canvas.height);

        // Chữ Redmi thanh lịch ở góc dưới bên trái
        ctx.save();
        ctx.translate(140, 1850);
        ctx.fillStyle = "rgba(255, 255, 255, 0.70)";
        ctx.font = "bold 58px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
        ctx.fillText("Redmi", 0, 0);
        ctx.restore();

        const tex = new THREE.CanvasTexture(canvas);
        tex.colorSpace = THREE.SRGBColorSpace;
        tex.flipY = false;
        tex.anisotropy = Math.min(this.renderer.capabilities.getMaxAnisotropy(), 8);
        return tex;
    }

    onResize() {
        this.camera.aspect = this.container.clientWidth / this.container.clientHeight;
        this.camera.updateProjectionMatrix();
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 3));
        this.renderer.setSize(this.container.clientWidth, this.container.clientHeight);
    }

    animate() {
        requestAnimationFrame(() => this.animate());

        // Hiệu ứng Lerp mượt mà khi tách hoặc lắp ốp
        if (this.caseMesh) {
            this.caseMesh.position.x += (this.targetCaseX - this.caseMesh.position.x) * 0.12;
            const targetCaseZ = (this.caseMesh.userData.backOffsetZ || 0)
                + Math.tan(this.phoneGroup.rotation.y) * this.targetCaseX;
            this.caseMesh.position.z += (targetCaseZ - this.caseMesh.position.z) * 0.12;
        }

        this.controls.update();
        this.renderer.render(this.scene, this.camera);
    }
}
