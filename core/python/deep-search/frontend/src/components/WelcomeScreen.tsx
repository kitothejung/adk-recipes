import { Button } from "@/components/ui/button";
import { InputForm } from "@/components/InputForm";

interface WelcomeScreenProps {
  handleSubmit: (query: string) => void;
  isLoading: boolean;
  onCancel: () => void;
}

export function WelcomeScreen({
  handleSubmit,
  isLoading,
  onCancel,
}: WelcomeScreenProps) {
  return (
    // 부모 레이아웃이 준 공간을 채우고, 카드 내용을 가운데에 배치합니다.
    <div className="flex-1 flex flex-col items-center justify-center p-4 overflow-hidden relative">
      
      {/* 카드 전체를 감싸는 영역입니다. */}
      {/* 배경, 흐림 효과, 안쪽 여백, 테두리, 그림자와 마우스 오버 효과를 적용합니다. */}
      <div className="w-full max-w-2xl z-10
                      bg-neutral-900/50 backdrop-blur-md 
                      p-8 rounded-2xl border border-neutral-700 
                      shadow-2xl shadow-black/60 
                      transition-all duration-300 hover:border-neutral-600">
        
        {/* 카드 제목과 소개 문구입니다. */}
        <div className="text-center space-y-4">
          <h1 className="text-4xl font-bold text-white flex items-center justify-center gap-3">
            ✨ Deep Search - ADK 🚀
          </h1>
          <p className="text-lg text-neutral-300 max-w-md mx-auto">
            Turns your questions into comprehensive reports!
          </p>
        </div>

        {/* 질문 입력 폼과 취소 버튼입니다. */}
        <div className="mt-8">
          <InputForm onSubmit={handleSubmit} isLoading={isLoading} context="homepage" />
          {isLoading && (
            <div className="mt-4 flex justify-center">
              <Button
                variant="outline"
                onClick={onCancel}
                className="text-red-400 hover:text-red-300 hover:bg-red-900/20 border-red-700/50" // 취소 버튼을 강조해서 표시합니다.
              >
                Cancel
              </Button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}