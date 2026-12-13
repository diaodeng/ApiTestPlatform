import {ElMessageBox} from "element-plus";
import {CaseStepTypeEnum, HrmDataTypeEnum} from "@/components/hrm/enum.js";
import {initStepData, initWebsocketData, initApiFormData} from "@/components/hrm/data-template.js";
import {randomString} from "@/utils/tools.js";
import i18n from "@/language/i18n";

// 纯 .js 模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案
const gt = (key, params) => i18n.global.t(key, params);


export function getStepDataByType(stepType) {
    if (!stepType) {
        ElMessageBox.alert(gt("hrmCase.params.paramError"), gt("hrmCase.params.errorTitle"), {type: "error"});
        return;
    }
    if (stepType === CaseStepTypeEnum.folder){
        return {};
    }

    if (stepType !== CaseStepTypeEnum.http && stepType !== CaseStepTypeEnum.websocket) {
        ElMessageBox.alert(gt("hrmCase.params.unsupportedStepType"), gt("hrmCase.params.errorTitle"), {type: "error"});
        return;
    }
    let tapData = initStepData;
    if (stepType === CaseStepTypeEnum.http) {
        tapData = JSON.parse(JSON.stringify(initStepData));
    } else if (stepType === CaseStepTypeEnum.websocket) {
        let stepData = JSON.parse(JSON.stringify(initStepData));
        stepData.request = JSON.parse(JSON.stringify(initWebsocketData));
        tapData = stepData;
    } else {
        return {};
    }
    tapData.step_id = randomString(10);

    tapData.step_type = stepType;
    return tapData;
}


export function getApiFormDataByType(apiType) {

    let apiFormData = initApiFormData;
    apiFormData = JSON.parse(JSON.stringify(initApiFormData));
    apiFormData.requestInfo.teststeps[0] = getStepDataByType(apiType);
    apiFormData.type = HrmDataTypeEnum.api;
    apiFormData.apiType = apiType;
    return apiFormData;
}